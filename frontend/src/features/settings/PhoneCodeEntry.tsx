import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'

import { authApi } from '@/api/auth'
import { Button, Input } from '@/components/ui'
import { errorMessage } from '@/lib/format'
import { useAuthStore } from '@/store/auth-store'

import { useAuthConfig } from '../auth/useAuthConfig'

const schema = z.object({
  otp_code: z.string().regex(/^\d{4,8}$/, 'Enter the code RentFlow sent you'),
})
type FormValues = z.infer<typeof schema>

/**
 * Where an owner types the code RentFlow staff sent to confirm their phone.
 *
 * Only while codes are handed over by a person: with texted codes the banner at
 * the top of the app asks for the SMS instead.
 */
export function PhoneCodeEntry() {
  const user = useAuthStore((state) => state.user)
  const setUser = useAuthStore((state) => state.setUser)
  const { otpDelivery } = useAuthConfig()
  const [serverError, setServerError] = useState<string | null>(null)

  const { register, handleSubmit, formState } = useForm<FormValues>({ resolver: zodResolver(schema) })

  const verify = useMutation({
    mutationFn: (values: FormValues) => authApi.verifyPhone(values.otp_code),
    onSuccess: (updated) => {
      setServerError(null)
      setUser(updated)
    },
    onError: (error) => setServerError(errorMessage(error, 'Invalid or expired code.')),
  })

  if (!user || user.is_phone_verified || otpDelivery !== 'manual') return null

  return (
    <form
      className="mt-3 rounded-card border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800/40"
      onSubmit={handleSubmit((values) => {
        setServerError(null)
        verify.mutate(values)
      })}
    >
      <p className="text-sm text-slate-600 dark:text-slate-300">
        RentFlow will send a verification code to {user.phone_number} on WhatsApp or SMS. Enter it
        here to confirm the number.
      </p>
      <div className="mt-2 flex flex-wrap items-start gap-2">
        <div>
          <Input
            aria-label="Verification code"
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={8}
            placeholder="123456"
            className="w-32"
            invalid={Boolean(formState.errors.otp_code)}
            {...register('otp_code')}
          />
          {formState.errors.otp_code && (
            <p className="mt-1 text-xs text-danger-600">{formState.errors.otp_code.message}</p>
          )}
        </div>
        <Button type="submit" size="md" loading={verify.isPending}>
          Verify phone
        </Button>
      </div>
      {serverError && <p className="mt-2 text-sm text-danger-700">{serverError}</p>}
    </form>
  )
}
