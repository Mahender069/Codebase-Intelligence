import * as amqp from 'amqplib';

const getRabbitUrl = (): string => process.env.RABBITMQ_URL ?? 'amqp://guest:guest@localhost:5672';

type RabbitConnection = {
  on(eventName: string, listener: (...args: unknown[]) => void): void;
  createChannel(): Promise<amqp.Channel>;
  close(): Promise<void>;
};

let connection: RabbitConnection | null = null;
let channel: amqp.Channel | null = null;

export async function getRabbitConnection(): Promise<RabbitConnection> {
  try {
    const rabbitUrl = getRabbitUrl();
    const raw = (await amqp.connect(rabbitUrl)) as unknown as RabbitConnection;
    connection = raw;
    connection.on('error', () => {
      connection = null;
      channel = null;
    });
    return connection;
  } catch (error) {
    console.error('[rabbitmq] connection failed:', error);
    throw error;
  }
}

export async function getRabbitChannel(): Promise<amqp.Channel> {
  try {
    if (channel) {
      try {
        await channel.assertQueue('ingestion', { durable: true });
        return channel;
      } catch {
        channel = null;
      }
    }

    const conn = await getRabbitConnection();
    channel = await conn.createChannel();
    return channel;
  } catch (error) {
    console.error('[rabbitmq] channel failed:', error);
    throw error;
  }
}

export async function ensureQueue(queueName: string): Promise<void> {
  const ch = await getRabbitChannel();
  await ch.assertQueue(queueName, { durable: true });
}

export async function closeRabbit(): Promise<void> {
  if (channel) {
    await channel.close();
    channel = null;
  }
  if (connection) {
    await connection.close();
    connection = null;
  }
}
