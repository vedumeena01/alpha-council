// Tie the built dashboard in dist/ to the source it came from, so a clone runs without Node.js and never shows old pages.
import { createHash } from 'node:crypto';
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';

const FILES = ['index.html', 'package-lock.json', 'postcss.config.js', 'tailwind.config.js', 'tsconfig.json', 'vite.config.ts'];
const sources = readdirSync('src', { recursive: true, withFileTypes: true })
  .filter((entry) => entry.isFile())
  .map((entry) => `${entry.parentPath}/${entry.name}`.replaceAll('\\', '/'))
  .filter((name) => !/\/(__tests__|test)\//.test(name));

const digest = createHash('sha256');
for (const name of [...FILES, ...sources].sort()) {
  digest.update(`${name}\0${readFileSync(name, 'utf8').replaceAll('\r\n', '\n')}`);
}
const stamp = digest.digest('hex');

if (process.argv.includes('--check')) {
  if (readFileSync('dist/source.txt', 'utf8').trim() !== stamp) {
    console.error('frontend/dist is older than its source. Run "npm run build" and commit the result.');
    process.exit(1);
  }
} else {
  writeFileSync('dist/source.txt', `${stamp}\n`);
}
