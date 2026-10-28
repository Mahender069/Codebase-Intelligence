import Redis from 'ioredis';

export const redis = new Redis(process.env.REDIS_URL ?? 'redis://localhost:6379', {
  lazyConnect: false,
  maxRetriesPerRequest: 1,
  enableOfflineQueue: false,
  connectTimeout: 2000,
});

redis.on('error', (error: unknown) => {
  console.warn('[redis] connection warning:', error instanceof Error ? error.message : String(error));
});

export async function getCached(key: string): Promise<string | null> {
  try {
    return await redis.get(key);
  } catch (error) {
    console.warn('[redis] cache read skipped:', { key, error: error instanceof Error ? error.message : String(error) });
    return null;
  }
}

export async function setCached(key: string, value: string, ttlSeconds: number): Promise<void> {
  try {
    await redis.set(key, value, 'EX', ttlSeconds);
  } catch (error) {
    console.warn('[redis] cache write skipped:', { key, error: error instanceof Error ? error.message : String(error) });
  }
}

export async function withRedisCache<T>(
  key: string,
  ttlSeconds: number,
  getter: () => Promise<T>,
): Promise<T> {
  try {
    const cached = await getCached(key);
    if (cached !== null) {
      return JSON.parse(cached) as T;
    }
  } catch (error) {
    console.warn('[redis] cache read failed:', error);
  }

  try {
    const value = await getter();
    await setCached(key, JSON.stringify(value), ttlSeconds);
    return value;
  } catch (error) {
    console.warn('[redis] cache getter failed:', error);
    throw error;
  }
}
