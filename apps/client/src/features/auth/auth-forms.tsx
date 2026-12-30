'use client';

import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { useState } from 'react';

import { Button } from '@/components/ui/button';
import { Field, TextInput } from '@/components/ui/field';
import { useAuth } from '@/features/auth/auth-provider';
import { ApiError } from '@/lib/api';
import { fieldErrors, loginSchema, registerSchema } from '@/lib/validation';

type Mode = 'login' | 'register';

export function AuthForm({ mode }: { mode: Mode }) {
  const { login, register } = useAuth();
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});

  async function onSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    const data = new FormData(event.currentTarget);
    const values = {
      email: String(data.get('email') ?? ''),
      password: String(data.get('password') ?? ''),
      confirmPassword: String(data.get('confirmPassword') ?? ''),
    };
    const parsed =
      mode === 'login'
        ? loginSchema.safeParse(values)
        : registerSchema.safeParse(values);
    if (!parsed.success) {
      setErrors(fieldErrors(parsed.error));
      return;
    }
    setErrors({});
    setPending(true);
    try {
      if (mode === 'login') {
        await login({ email: parsed.data.email, password: parsed.data.password });
      } else {
        await register({
          email: parsed.data.email,
          password: parsed.data.password,
        });
      }
      router.push('/dashboard');
      router.refresh();
    } catch (error) {
      setFormError(
        error instanceof ApiError
          ? error.detail
          : 'The request could not be completed. Check the API connection and try again.',
      );
    } finally {
      setPending(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4" noValidate>
      {formError ? (
        <div role="alert" className="rounded-lg border border-danger/40 bg-danger/10 p-3 text-sm text-danger">
          {formError}
        </div>
      ) : null}
      <Field label="Email" htmlFor={`${mode}-email`} error={errors.email}>
        <TextInput
          id={`${mode}-email`}
          name="email"
          type="email"
          autoComplete="email"
          placeholder="you@example.com"
          invalid={Boolean(errors.email)}
          required
        />
      </Field>
      <Field
        label="Password"
        htmlFor={`${mode}-password`}
        error={errors.password}
        hint={mode === 'register' ? 'At least 12 characters.' : undefined}
      >
        <TextInput
          id={`${mode}-password`}
          name="password"
          type="password"
          autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
          invalid={Boolean(errors.password)}
          required
        />
      </Field>
      {mode === 'register' ? (
        <Field
          label="Confirm password"
          htmlFor="register-confirm"
          error={errors.confirmPassword}
        >
          <TextInput
            id="register-confirm"
            name="confirmPassword"
            type="password"
            autoComplete="new-password"
            invalid={Boolean(errors.confirmPassword)}
            required
          />
        </Field>
      ) : null}
      <Button type="submit" className="w-full" disabled={pending}>
        {pending ? 'Working…' : mode === 'login' ? 'Sign in' : 'Create account'}
      </Button>
      <p className="text-center text-sm text-muted">
        {mode === 'login' ? (
          <>
            New here?{' '}
            <Link href="/register" className="font-medium text-accent underline-offset-4 hover:underline">
              Create an account
            </Link>
          </>
        ) : (
          <>
            Already registered?{' '}
            <Link href="/login" className="font-medium text-accent underline-offset-4 hover:underline">
              Sign in
            </Link>
          </>
        )}
      </p>
    </form>
  );
}
