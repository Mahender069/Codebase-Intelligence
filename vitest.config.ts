import { defineConfig } from 'vitest/config';

export default defineConfig({
  test: {
    globals: true,
    environment: 'node',
    setupFiles: ['./tests/setup/global.ts'],
    exclude: ['node_modules', 'dist', 'frontend/**'],
    testTimeout: 180000,
    hookTimeout: 180000,
    coverage: {
      provider: 'v8',
      reporter: ['text', 'lcov'],
      include: ['src/**/*.ts'],
      exclude: ['src/index.ts', 'src/worker.ts'],
    },
    poolOptions: {
      threads: {
        singleThread: true,
      },
    },
  },
});
