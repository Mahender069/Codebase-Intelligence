import { PrismaClient } from '@prisma/client';

const globalForPrisma = globalThis as typeof globalThis & {
  __codebaseIntelligencePrisma?: { url: string; client: PrismaClient };
};

function getPrismaClient(): PrismaClient {
  const url = process.env.DATABASE_URL ?? 'postgresql://postgres:postgres@localhost:5432/rag';
  const cached = globalForPrisma.__codebaseIntelligencePrisma;

  if (cached && cached.url === url) {
    return cached.client;
  }

  if (cached) {
    cached.client.$disconnect().catch(() => undefined);
  }

  const client = new PrismaClient({
    datasources: {
      db: {
        url,
      },
    },
  });

  globalForPrisma.__codebaseIntelligencePrisma = { url, client };
  return client;
}

export const prisma = new Proxy({} as PrismaClient, {
  get(_target, prop, receiver) {
    const client = getPrismaClient();
    const value = Reflect.get(client, prop, receiver);
    return typeof value === 'function' ? value.bind(client) : value;
  },
  set(_target, prop, value) {
    const client = getPrismaClient();
    Reflect.set(client, prop, value);
    return true;
  },
  has(_target, prop) {
    return prop in getPrismaClient();
  },
  ownKeys() {
    return Reflect.ownKeys(getPrismaClient());
  },
  getOwnPropertyDescriptor(_target, prop) {
    const descriptor = Object.getOwnPropertyDescriptor(getPrismaClient(), prop as string);
    return descriptor ?? undefined;
  },
});
