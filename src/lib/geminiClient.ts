import { GoogleGenAI } from '@google/genai';

const apiKey = process.env.GEMINI_API_KEY ?? '';
const client = apiKey ? new GoogleGenAI({ apiKey }) : null;

export async function geminiComplete(prompt: string): Promise<string> {
  if (!client) {
    throw new Error('GEMINI_API_KEY is not configured. Add it to your environment before using Gemini.');
  }

  try {
    const response = await client.models.generateContent({
      model: 'gemini-3.6-flash',
      contents: prompt,
      config: {
        temperature: 0.2,
        maxOutputTokens: 1024,
      },
    });

    const text = response.text?.trim();
    return text && text.length > 0 ? text : 'FACTUAL';
  } catch (error) {
    console.error('[gemini] completion failed:', error);
    throw error;
  }
}
