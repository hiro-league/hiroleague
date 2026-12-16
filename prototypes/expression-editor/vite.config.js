// The expression editor's page (Hiro Row 1 - Body, phase 4A), on its environment's port (env4: 7448).
// It shows Hiro's own face (the admin's hiro-face/body, its models from the admin's static folder: never copied) and
// reads and writes Hiro's own expressions file through /__expressions, so what is kept here is what the face shows.
import { readFileSync, writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const ADMIN = fileURLToPath(new URL('../../admin_frontend/', import.meta.url));
const FILE = `${ADMIN}src/lib/features/hiro-face/body/expressions.json`;

function expressionsFile() {
  return {
    name: 'expressions-file',
    configureServer(server) {
      server.middlewares.use('/__expressions', (req, res) => {
        if (req.method === 'GET') {
          res.setHeader('Content-Type', 'application/json');
          return res.end(readFileSync(FILE, 'utf8'));
        }
        if (req.method !== 'PUT') {
          res.statusCode = 405;
          return res.end();
        }
        let body = '';
        req.on('data', (c) => (body += c));
        req.on('end', () => {
          try {
            const data = JSON.parse(body);
            if (!data || typeof data !== 'object' || !data.neutral) throw new Error('not an expressions file');
            writeFileSync(FILE, `${JSON.stringify(data, null, 2)}\n`);
            res.statusCode = 204;
            res.end();
          } catch (e) {
            res.statusCode = 400;
            res.end(String(e.message ?? e));
          }
        });
      });
    },
  };
}

export default {
  publicDir: `${ADMIN}static`,
  plugins: [expressionsFile()],
  server: {
    host: '127.0.0.1',
    port: Number(process.env.PORT || 7448),
    strictPort: true,
    fs: { allow: ['.', ADMIN] },
    // The page saves the file itself: its own write is no reason to reload the page.
    watch: { ignored: ['**/hiro-face/body/expressions.json'] },
  },
};
