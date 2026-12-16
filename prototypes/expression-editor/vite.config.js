// mockup (Hiro Row 1 - Body, phase 4A): the expression editor's page, on env4's port 7448 while its task runs.
// Hiro's parts (the glTF models) are the proof's own, read from its public folder: never copied.
export default {
  publicDir: '../hiro-face/public',
  server: { host: '127.0.0.1', port: Number(process.env.PORT || 7448), strictPort: true },
};
