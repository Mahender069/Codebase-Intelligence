export async function toolCall(_query: string): Promise<string> {
  try {
    return 'This request requires a GitHub API action, which is not configured in this local environment.';
  } catch (error) {
    console.error('[agent] toolCall failed:', error);
    throw error;
  }
}
