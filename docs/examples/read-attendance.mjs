// Documentation example: Playwright 1.64.1, Node.js 22, existing Chrome session.
// Reads attendance tables only. Does not send messages or submit forms.
import { chromium } from 'playwright';
import { writeFile } from 'node:fs/promises';

const origin = 'https://school.example';
const browser = await chromium.connectOverCDP('http://127.0.0.1:9222', {
  noDefaults: true,
});
try {
  const pages = browser.contexts().flatMap(context => context.pages())
    .filter(page => {
      try { return new URL(page.url()).origin === origin; }
      catch { return false; }
    });
  if (pages.length !== 1) {
    throw new Error('Leave exactly one school-site tab in the dedicated Chrome profile.');
  }
  const page = pages[0];
  const response = await page.goto(origin + '/dziennik/statystykafrekwencji', {
    waitUntil: 'domcontentloaded', timeout: 20000,
  });
  if (!response?.ok() || new URL(page.url()).pathname !== '/dziennik/statystykafrekwencji') {
    throw new Error('Unexpected response or navigation; log in manually and check the page.');
  }
  await page.locator('#content table').first().waitFor({ state: 'visible', timeout: 10000 });
  const tables = await page.locator('#content table').evaluateAll(elements =>
    elements.map(table => ({
      rows: Array.from(table.rows, row => ({
        cells: Array.from(row.cells, cell => ({
          kind: cell.tagName.toLowerCase(),
          text: cell.textContent.replace(/\s+/g, ' ').trim(),
          colspan: cell.colSpan,
          rowspan: cell.rowSpan,
        })),
      })),
    })));
  const output = {
    schema_version: 1,
    source_url: page.url(),
    captured_at: new Date().toISOString(),
    provider: 'playwright-browser-dom',
    title: await page.title(),
    tables,
  };
  const filename = 'attendance-tables-' + Date.now() + '.json';
  await writeFile(filename, JSON.stringify(output, null, 2) + '\n', {
    mode: 0o600, flag: 'wx',
  });
  console.log(`Saved ${tables.length} tables to ${filename}`);
} finally {
  // Disconnect from external Chrome; do not close its existing context.
  await browser.close();
}
