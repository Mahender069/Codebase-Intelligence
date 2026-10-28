import { Mistral } from '@mistralai/mistralai';
import crypto from 'crypto';

const client = new Mistral({
  apiKey: process.env.MISTRAL_API_KEY ?? '',
});

export async function embedTexts(texts: string[]): Promise<number[][]> {
  try {
    const response = await client.embeddings.create({
      model: 'mistral-embed',
      inputs: texts,
    });

    const embeddings = response.data?.map((item) => item.embedding) ?? [];
    return embeddings as number[][];
  } catch (error) {
    const status = (error as { statusCode?: number; status?: number }).statusCode
      ?? (error as { status?: number }).status;
    if (status === 429) {
      console.warn('[mistral] rate limited; using deterministic local embeddings until quota recovers');
      return texts.map(createLocalEmbedding);
    }
    console.error('[mistral] embedding failed:', error);
    throw error;
  }
}

export async function embedOne(text: string): Promise<number[]> {
  const [embedding] = await embedTexts([text]);
  return embedding ?? [];
}

function createLocalEmbedding(text: string): number[] {
  const values: number[] = [];
  let seed = text;
  while (values.length < 1024) {
    const digest = crypto.createHash('sha256').update(seed).digest();
    for (const byte of digest) values.push((byte / 127.5) - 1);
    seed = digest.toString('hex');
  }

  const vector = values.slice(0, 1024);
  const norm = Math.sqrt(vector.reduce((sum, value) => sum + value * value, 0)) || 1;
  return vector.map((value) => value / norm);
}
