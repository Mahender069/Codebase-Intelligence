import { z } from 'zod';

const email = z.string().trim().min(1, 'Email is required.').email('Enter a valid email address.');

export const loginSchema = z.object({
  email,
  password: z.string().min(1, 'Password is required.').max(128, 'Password is too long.'),
});

export const registerSchema = z
  .object({
    email,
    password: z
      .string()
      .min(12, 'Use at least 12 characters.')
      .max(128, 'Use at most 128 characters.'),
    confirmPassword: z.string().min(1, 'Confirm your password.'),
  })
  .refine((values) => values.password === values.confirmPassword, {
    path: ['confirmPassword'],
    message: 'Passwords do not match.',
  });

const githubRepositoryPattern =
  /^https:\/\/github\.com\/[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+\/?$/;

export const repositorySchema = z.object({
  repoUrl: z
    .string()
    .trim()
    .min(1, 'Repository URL is required.')
    .max(1024, 'Repository URL is too long.')
    .regex(
      githubRepositoryPattern,
      'Use a canonical public GitHub URL, for example https://github.com/owner/project.',
    ),
  includeHistory: z.boolean().default(false),
});

export type LoginValues = z.infer<typeof loginSchema>;
export type RegisterValues = z.infer<typeof registerSchema>;
export type RepositoryValues = z.input<typeof repositorySchema>;

export function fieldErrors(error: z.ZodError): Record<string, string> {
  const result: Record<string, string> = {};
  for (const issue of error.issues) {
    const key = issue.path[0];
    if (typeof key === 'string' && !result[key]) {
      result[key] = issue.message;
    }
  }
  return result;
}
