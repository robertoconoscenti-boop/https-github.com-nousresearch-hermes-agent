import { useStore } from '@nanostores/react'
import type { ComponentProps, ReactNode } from 'react'
import { useCallback, useEffect, useState } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'

import { Button } from '@/components/ui/button'
import { Codicon } from '@/components/ui/codicon'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger
} from '@/components/ui/dropdown-menu'
import { Tip } from '@/components/ui/tooltip'
import type { DesktopConnectionConfig } from '@/global'
import { useI18n } from '@/i18n'
import { triggerHaptic } from '@/lib/haptics'
import { cn } from '@/lib/utils'
import { $gatewaySwitching } from '@/store/gateway-switch'
import { $hapticsMuted, toggleHapticsMuted } from '@/store/haptics'
import { toggleKeybindPanel } from '@/store/keybinds'
import {
  $fileBrowserOpen,
  $panesFlipped,
  $sidebarOpen,
  toggleFileBrowserOpen,
  togglePanesFlipped,
  toggleSidebarOpen
} from '@/store/layout'
import { notify, notifyError } from '@/store/notifications'
import { $connection } from '@/store/session'

import { appViewForPath, isOverlayView, SETTINGS_ROUTE } from '../routes'

import { titlebarButtonClass } from './titlebar'

export interface TitlebarTool {
  id: string
  label: string
  active?: boolean
  className?: string
  disabled?: boolean
  hidden?: boolean
  href?: string
  icon: ReactNode
  onSelect?: () => void
  title?: string
  to?: string
}

export type TitlebarToolSide = 'left' | 'right'
export type SetTitlebarToolGroup = (id: string, tools: readonly TitlebarTool[], side?: TitlebarToolSide) => void

type GatewayMode = 'local' | 'remote' | 'cloud'

interface TitlebarControlsProps extends ComponentProps<'div'> {
  leftTools?: readonly TitlebarTool[]
  tools?: readonly TitlebarTool[]
  onOpenSettings: () => void
}

function modeIcon(mode: GatewayMode, busy = false): string {
  if (busy) {
    return 'loading'
  }

  if (mode === 'cloud') {
    return 'cloud'
  }

  if (mode === 'remote') {
    return 'globe'
  }

  return 'home'
}

function canUseRemoteLike(config: DesktopConnectionConfig | null | undefined): boolean {
  if (!config?.remoteUrl) {
    return false
  }

  return config.remoteAuthMode === 'oauth' ? config.remoteOauthConnected : config.remoteTokenSet
}

export function TitlebarControls({ leftTools = [], tools = [], onOpenSettings }: TitlebarControlsProps) {
  const { t } = useI18n()
  const navigate = useNavigate()
  const location = useLocation()
  const hapticsMuted = useStore($hapticsMuted)
  const fileBrowserOpen = useStore($fileBrowserOpen)
  const sidebarOpen = useStore($sidebarOpen)
  const panesFlipped = useStore($panesFlipped)
  const connection = useStore($connection)
  const gatewaySwitching = useStore($gatewaySwitching)
  const [gatewayBusy, setGatewayBusy] = useState(false)
  const [menuOpen, setMenuOpen] = useState(false)
  const [savedConfig, setSavedConfig] = useState<DesktopConnectionConfig | null>(null)

  const busy = gatewayBusy || gatewaySwitching
  // Saved provenance (cloud/remote/local) for the checkmarks; live connection is
  // only ever local|remote so cloud needs the saved config to show correctly.
  const selectedMode: GatewayMode =
    savedConfig?.mode === 'cloud' || savedConfig?.mode === 'remote' || savedConfig?.mode === 'local'
      ? savedConfig.mode
      : connection?.mode === 'remote'
        ? 'remote'
        : 'local'

  const refreshSavedConfig = useCallback(async () => {
    const desktop = window.hermesDesktop

    if (!desktop?.getConnectionConfig) {
      return
    }

    try {
      setSavedConfig(await desktop.getConnectionConfig())
    } catch {
      // Keep last known config; a transient IPC miss shouldn't blank the menu.
    }
  }, [])

  useEffect(() => {
    void refreshSavedConfig()
  }, [connection?.mode, connection?.baseUrl, refreshSavedConfig])

  useEffect(() => {
    if (menuOpen) {
      void refreshSavedConfig()
    }
  }, [menuOpen, refreshSavedConfig])

  const toggleHaptics = () => {
    if (!hapticsMuted) {
      triggerHaptic('tap')
    }

    toggleHapticsMuted()

    if (hapticsMuted) {
      window.requestAnimationFrame(() => triggerHaptic('success'))
    }
  }

  // Soft-switch the saved connection mode. Remote/cloud credentials stay on
  // disk when flipping to local so the menu can re-apply them later. Missing
  // remote/cloud setup opens Settings → Gateway instead of failing mid-switch.
  const selectGatewayMode = useCallback(
    async (mode: GatewayMode) => {
      const desktop = window.hermesDesktop
      const copy = t.titlebar

      if (!desktop?.applyConnectionConfig || !desktop.getConnectionConfig || busy) {
        return
      }

      if (selectedMode === mode && !busy) {
        // Already on this mode — still open settings for remote/cloud so the
        // user can re-auth / re-pick without hunting the nav.
        if (mode !== 'local') {
          navigate(`${SETTINGS_ROUTE}?tab=gateway`)
        }

        return
      }

      setGatewayBusy(true)
      triggerHaptic('tap')

      try {
        if (mode === 'local') {
          // Cloud→local intentionally wipes the cloud block in coerceDesktopConnectionConfig.
          // Snapshot the live remote as a plain remote first so Remote stays one click away.
          const live = await desktop.getConnectionConfig().catch(() => null)

          if (live?.mode === 'cloud' && live.remoteUrl) {
            await desktop.saveConnectionConfig({
              mode: 'remote',
              remoteAuthMode: live.remoteAuthMode,
              remoteUrl: live.remoteUrl
            })
          }

          const next = await desktop.applyConnectionConfig({ mode: 'local' })
          setSavedConfig(next)
          notify({ kind: 'success', message: copy.gatewaySwitchLocalMessage, title: copy.gatewayModeLocal })

          return
        }

        const config = await desktop.getConnectionConfig()

        if (!canUseRemoteLike(config)) {
          navigate(`${SETTINGS_ROUTE}?tab=gateway`)
          notify({
            kind: 'info',
            message: mode === 'cloud' ? copy.gatewaySwitchNeedsCloudMessage : copy.gatewaySwitchNeedsSetupMessage,
            title: mode === 'cloud' ? copy.gatewaySwitchNeedsCloudTitle : copy.gatewaySwitchNeedsSetupTitle
          })

          return
        }

        // After a local hop the saved mode collapses to 'local' while the remote
        // block (url/token/cookies) is retained. Re-apply with the requested mode.
        const next = await desktop.applyConnectionConfig({
          mode,
          remoteAuthMode: config.remoteAuthMode,
          remoteUrl: config.remoteUrl,
          cloudOrg: mode === 'cloud' ? config.cloudOrg || undefined : undefined
        })
        setSavedConfig(next)
        notify({
          kind: 'success',
          message: mode === 'cloud' ? copy.gatewaySwitchCloudMessage : copy.gatewaySwitchRemoteMessage,
          title: mode === 'cloud' ? copy.gatewayModeCloud : copy.gatewayModeRemote
        })
      } catch (err) {
        notifyError(err, t.titlebar.gatewaySwitchFailed)
      } finally {
        setGatewayBusy(false)
      }
    },
    [busy, navigate, selectedMode, t.titlebar]
  )

  // Each titlebar button controls the pane physically on its side, so a flip
  // swaps which pane each one toggles. Default: sessions left, file browser
  // right. Flipped: file browser left, sessions right. Sidebar toggles never
  // carry an active highlight — they're plain show/hide affordances.
  const fileBrowserEdge = { open: fileBrowserOpen, toggle: toggleFileBrowserOpen }
  const sessionsEdge = { open: sidebarOpen, toggle: toggleSidebarOpen }
  const leftEdge = panesFlipped ? fileBrowserEdge : sessionsEdge
  const rightEdge = panesFlipped ? sessionsEdge : fileBrowserEdge

  const leftToolbarTools: TitlebarTool[] = [
    {
      icon: <Codicon name="layout-sidebar-left" />,
      id: 'sidebar',
      label: leftEdge.open ? t.titlebar.hideSidebar : t.titlebar.showSidebar,
      onSelect: () => {
        triggerHaptic('tap')
        leftEdge.toggle()
      }
    },
    {
      icon: <Codicon name="arrow-swap" />,
      id: 'flip-panes',
      label: t.titlebar.swapSidebarSides,
      onSelect: () => {
        triggerHaptic('tap')
        togglePanesFlipped()
      },
      title: t.titlebar.swapSidebarSidesTitle
    },
    ...leftTools
  ]

  const rightSidebarTool: TitlebarTool = {
    icon: <Codicon name="layout-sidebar-right" />,
    id: 'right-sidebar',
    label: rightEdge.open ? t.titlebar.hideRightSidebar : t.titlebar.showRightSidebar,
    onSelect: () => {
      triggerHaptic('tap')
      rightEdge.toggle()
    }
  }

  // Static system tools — always pinned to the screen's right edge. Gateway
  // mode is rendered separately as a dropdown (not a plain TitlebarTool) so
  // the click opens Local / Remote / Cloud instead of toggling.
  const systemTools: TitlebarTool[] = [
    {
      active: hapticsMuted,
      icon: <Codicon name={hapticsMuted ? 'mute' : 'unmute'} />,
      id: 'haptics',
      label: hapticsMuted ? t.titlebar.unmuteHaptics : t.titlebar.muteHaptics,
      onSelect: toggleHaptics
    },
    {
      icon: <Codicon name="keyboard" />,
      id: 'keybinds',
      label: t.titlebar.openKeybinds,
      onSelect: () => {
        triggerHaptic('open')
        toggleKeybindPanel()
      }
    },
    {
      icon: <Codicon name="settings-gear" />,
      id: 'settings',
      label: t.titlebar.openSettings,
      onSelect: () => {
        triggerHaptic('open')
        onOpenSettings()
      }
    }
  ]

  // While a full-screen overlay (settings, command center, …) is open it should
  // visually own the window. These control clusters are `fixed` at a higher
  // z-index than the overlay card, so they'd otherwise bleed over it — hide them
  // and let the overlay's own chrome (close button, drag region) take over.
  if (isOverlayView(appViewForPath(location.pathname))) {
    return null
  }

  const visibleSystemTools = systemTools.filter(tool => !tool.hidden)
  const settingsTool = visibleSystemTools.find(tool => tool.id === 'settings')
  const visibleSystemToolsBeforeSettings = visibleSystemTools.filter(
    tool => tool.id !== 'settings' && tool.id !== 'gateway-mode'
  )
  const visiblePaneTools = tools.filter(tool => !tool.hidden)

  const gatewayTriggerClass = cn(
    titlebarButtonClass,
    'bg-transparent select-none',
    selectedMode !== 'local' && 'text-foreground'
  )

  // Only list gateways the user can actually switch to. Unconfigured remote /
  // cloud stay out of the menu — use "Gateway settings" to add them. The
  // currently-selected mode always stays visible so a live remote/cloud hop
  // still shows a checkmark even if credentials just lapsed.
  const remoteConfigured = canUseRemoteLike(savedConfig) && savedConfig?.mode !== 'cloud'
  const cloudConfigured = canUseRemoteLike(savedConfig) && savedConfig?.mode === 'cloud'
  const showRemote = selectedMode === 'remote' || remoteConfigured
  const showCloud = selectedMode === 'cloud' || cloudConfigured

  const modeItems: { mode: GatewayMode; icon: string; label: string; hint: string }[] = [
    {
      mode: 'local',
      icon: 'home',
      label: t.titlebar.gatewayModeLocal,
      hint: t.titlebar.gatewayModeLocalHint
    },
    ...(showRemote
      ? [
          {
            mode: 'remote' as const,
            icon: 'globe',
            label: t.titlebar.gatewayModeRemote,
            hint: t.titlebar.gatewayModeRemoteHint
          }
        ]
      : []),
    ...(showCloud
      ? [
          {
            mode: 'cloud' as const,
            icon: 'cloud',
            label: t.titlebar.gatewayModeCloud,
            hint: t.titlebar.gatewayModeCloudHint
          }
        ]
      : [])
  ]

  return (
    <>
      <div
        aria-label={t.shell.windowControls}
        className="fixed left-(--titlebar-controls-left) top-(--titlebar-controls-top) z-70 flex translate-y-0.5 flex-row items-center gap-x-1 pointer-events-auto select-none [-webkit-app-region:no-drag]"
      >
        {leftToolbarTools
          .filter(tool => !tool.hidden)
          .map(tool => (
            <TitlebarToolButton key={tool.id} navigate={navigate} tool={tool} />
          ))}
      </div>

      {/*
        Pane-scoped tools (preview's monitor / devtools / refresh / X) render
        as their own fixed cluster. AppShell sets --shell-preview-toolbar-gap
        to either the static cluster's width (file-browser closed → cluster
        sits flush against system tools) or the file-browser pane's width
        (file-browser open → cluster sits flush against the file-browser pane,
        i.e. at the preview pane's right edge). No margin hacks needed.
      */}
      {visiblePaneTools.length > 0 && (
        <div
          aria-label={t.shell.paneControls}
          className="fixed top-[calc(var(--titlebar-controls-top)+var(--right-rail-top-inset,0px))] right-[calc(var(--titlebar-tools-right)+var(--shell-preview-toolbar-gap,0))] z-70 flex flex-row items-center gap-x-1 pointer-events-auto select-none [-webkit-app-region:no-drag]"
        >
          {visiblePaneTools.map(tool => (
            <TitlebarToolButton key={tool.id} navigate={navigate} tool={tool} />
          ))}
        </div>
      )}

      <div
        aria-label={t.shell.appControls}
        className="fixed right-(--titlebar-tools-right) top-(--titlebar-controls-top) z-70 flex flex-row items-center justify-end gap-x-1 pointer-events-auto select-none [-webkit-app-region:no-drag]"
      >
        {visibleSystemToolsBeforeSettings.map(tool => (
          <TitlebarToolButton key={tool.id} navigate={navigate} tool={tool} />
        ))}

        <DropdownMenu onOpenChange={setMenuOpen} open={menuOpen}>
          <Tip label={t.titlebar.gatewayModeMenuTitle}>
            <DropdownMenuTrigger asChild>
              <Button
                aria-label={t.titlebar.gatewayModeMenuTitle}
                aria-pressed={selectedMode !== 'local' || undefined}
                className={gatewayTriggerClass}
                disabled={busy}
                onPointerDown={event => event.stopPropagation()}
                size="icon-titlebar"
                type="button"
                variant="ghost"
              >
                <Codicon name={modeIcon(selectedMode, busy)} spinning={busy} />
              </Button>
            </DropdownMenuTrigger>
          </Tip>
          <DropdownMenuContent align="end" className="min-w-52" side="bottom" sideOffset={6}>
            <DropdownMenuLabel>{t.titlebar.gatewayModeMenuTitle}</DropdownMenuLabel>
            <DropdownMenuSeparator />
            {modeItems.map(item => {
              const active = selectedMode === item.mode

              return (
                <DropdownMenuItem
                  className="gap-2"
                  disabled={busy}
                  key={item.mode}
                  onSelect={() => {
                    void selectGatewayMode(item.mode)
                  }}
                >
                  <Codicon name={item.icon} size="0.875rem" />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate font-medium">{item.label}</span>
                    <span className="truncate text-[0.65rem] text-muted-foreground">{item.hint}</span>
                  </span>
                  {active ? <Codicon className="text-foreground" name="check" size="0.75rem" /> : null}
                </DropdownMenuItem>
              )
            })}
            <DropdownMenuSeparator />
            <DropdownMenuItem
              className="gap-2"
              onSelect={() => {
                navigate(`${SETTINGS_ROUTE}?tab=gateway`)
              }}
            >
              <Codicon name="settings-gear" size="0.875rem" />
              <span className="truncate">{t.titlebar.gatewayModeOpenSettings}</span>
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>

        {settingsTool && <TitlebarToolButton navigate={navigate} tool={settingsTool} />}
        <TitlebarToolButton navigate={navigate} tool={rightSidebarTool} />
      </div>
    </>
  )
}

function TitlebarToolButton({ navigate, tool }: { navigate: ReturnType<typeof useNavigate>; tool: TitlebarTool }) {
  // Titlebar actions never show an active background — state reads from the
  // icon itself (e.g. the mute/unmute glyph). aria-pressed still carries it
  // for a11y.
  const className = cn(titlebarButtonClass, 'bg-transparent select-none', tool.className)

  if (tool.href) {
    return (
      <Tip label={tool.title ?? tool.label}>
        <Button asChild className={className} size="icon-titlebar" variant="ghost">
          <a
            aria-label={tool.label}
            href={tool.href}
            onPointerDown={event => event.stopPropagation()}
            rel="noreferrer"
            target="_blank"
          >
            {tool.icon}
          </a>
        </Button>
      </Tip>
    )
  }

  return (
    <Tip label={tool.title ?? tool.label}>
      <Button
        aria-label={tool.label}
        aria-pressed={tool.active ?? undefined}
        className={className}
        disabled={tool.disabled}
        onClick={() => {
          if (tool.to) {
            navigate(tool.to)
          }

          tool.onSelect?.()
        }}
        onPointerDown={event => event.stopPropagation()}
        size="icon-titlebar"
        type="button"
        variant="ghost"
      >
        {tool.icon}
      </Button>
    </Tip>
  )
}
