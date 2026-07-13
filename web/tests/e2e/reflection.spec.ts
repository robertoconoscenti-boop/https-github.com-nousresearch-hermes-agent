import { test, expect } from '@playwright/test';

test.describe('Reflection Dashboard', () => {
  test.beforeEach(async ({ page }) => {
    await page.goto('/reflection');
    // Wait for the Project Index to load with data
    await expect(page.getByText(/projects/).first()).toBeVisible({ timeout: 15000 });
  });

  test('Tier 1: Dashboard loads with populated Project Index', async ({ page }) => {
    // The project count should show a number > 0
    const projectCount = page.getByText(/^\d+ projects/);
    await expect(projectCount).toBeVisible();
    const text = await projectCount.textContent();
    const match = text?.match(/(\d+) projects/);
    expect(match).toBeTruthy();
    const count = parseInt(match![1], 10);
    expect(count).toBeGreaterThan(0);
  });

  test('Tier 1: Project cards render with data', async ({ page }) => {
    // Verify at least one project card is visible with session count
    const sessionCard = page.getByText('sessions').first();
    await expect(sessionCard).toBeVisible({ timeout: 10000 });
  });

  test('Tier 2: Topic Map tab loads data', async ({ page }) => {
    // Click the Topic Map tab
    await page.getByRole('button', { name: 'Topic Map' }).click();
    
    // Wait for topic clusters to appear
    await expect(page.getByText('Topic Clusters')).toBeVisible({ timeout: 10000 });
    
    // Verify clusters are populated
    const clusterCard = page.getByText('terms').first();
    await expect(clusterCard).toBeVisible({ timeout: 5000 });
  });

  test('Tier 2: Top Terms section loads', async ({ page }) => {
    await page.getByRole('button', { name: 'Topic Map' }).click();
    await expect(page.getByText('Top Terms')).toBeVisible({ timeout: 10000 });
    
    // Should have term badges
    const termBadges = page.locator('[tone="secondary"]');
    await expect(termBadges.first()).toBeVisible({ timeout: 5000 });
  });

  test('Tier 2: Kanban tab loads data', async ({ page }) => {
    await page.getByRole('button', { name: 'Kanban Boards' }).click();
    
    // Wait for kanban boards to appear
    await expect(page.getByText(/boards/)).toBeVisible({ timeout: 10000 });
    
    // Should show active count
    const activeText = page.getByText(/active/);
    await expect(activeText).toBeVisible({ timeout: 5000 });
  });

  test('Tier 2: Research Index tab loads data', async ({ page }) => {
    await page.getByRole('button', { name: 'Research Index' }).click();
    
    // Should show documents count
    await expect(page.getByText(/documents/)).toBeVisible({ timeout: 10000 });
    
    // Should show KB sizes
    const kbBadge = page.getByText(/KB/);
    await expect(kbBadge.first()).toBeVisible({ timeout: 5000 });
  });

  test('Tier 2: Timeline tab loads data', async ({ page }) => {
    await page.getByRole('button', { name: 'Timeline' }).click();
    
    // Should show session count
    await expect(page.getByText(/sessions/)).toBeVisible({ timeout: 10000 });
    
    // Heatmap should be visible
    await expect(page.getByText('Usage Heatmap')).toBeVisible({ timeout: 5000 });
  });

  test('Tier 3: Time range filter changes data', async ({ page }) => {
    // Click 1mo filter
    await page.getByRole('radio', { name: '1mo' }).click();
    
    // Wait for data to refresh
    await page.waitForTimeout(2000);
    
    // Project count should update (might be same or smaller, but not error)
    const projectCount = page.getByText(/^\d+ projects/);
    await expect(projectCount).toBeVisible({ timeout: 10000 });
  });

  test('Tier 3: Project cards show correct status badges', async ({ page }) => {
    // Check for task status indicators on kanban boards
    const doneBadge = page.getByText(/done/).first();
    const activeBadge = page.getByText(/active/).first();
    
    // At least one of these should be visible
    await expect(doneBadge.or(activeBadge)).toBeVisible({ timeout: 10000 });
  });
});
