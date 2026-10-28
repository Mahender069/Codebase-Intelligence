import 'dotenv/config';
import { startWorker } from './worker';

const stopWorker = await startWorker();
console.info('[worker] standalone worker started');

const shutdown = async (): Promise<void> => {
  await stopWorker();
  process.exit(0);
};

process.once('SIGINT', shutdown);
process.once('SIGTERM', shutdown);