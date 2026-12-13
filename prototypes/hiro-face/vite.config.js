import { readFileSync } from 'node:fs';

// Plain http on 7648. With HIRO_FACE_HTTPS=1, HTTPS on 7649 with the self-signed certificate in .cert/ (not in git):
// browsers offer WebGPU only to a secure page, so a phone on the LAN needs this one to run it.
const https =
  process.env.HIRO_FACE_HTTPS === '1'
    ? { key: readFileSync('.cert/key.pem'), cert: readFileSync('.cert/cert.pem') }
    : undefined;

// The two servers run side by side (the second with --bypass-lock), each with its own cache of dependencies.
export default {
  cacheDir: https ? 'node_modules/.vite-https' : 'node_modules/.vite',
  server: { host: true, port: https ? 7649 : 7648, strictPort: true, https },
};
