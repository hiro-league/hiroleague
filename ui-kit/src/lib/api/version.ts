// The app's version answer (components/version.ts), from its health route: the backend kit's version answer
// (hiro_extension_kit/version.py), which every app's GET /api/health adds.
import type { PieceVersion } from '$kit/components/version';
import { api } from './client';

export const getVersion = (signal?: AbortSignal) => api<PieceVersion>('health', { signal });
