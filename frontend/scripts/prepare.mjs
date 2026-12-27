import { copyFile, mkdir, rm } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const source = path.join(root, 'server', 'api.ts');
const route = path.join(root, 'app', 'api', 'v1', '[...path]', 'route.ts');
const hosted = process.env.VERCEL === '1' || process.env.SOCIAL_INBOX_SERVER === '1';

if (hosted) {
  await mkdir(path.dirname(route), { recursive: true });
  await copyFile(source, route);
} else {
  // Static Docker builds must not contain an API route (Next.js export forbids it).
  await rm(route, { force: true });
}
