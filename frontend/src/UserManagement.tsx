import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { api } from './api'
import { Button } from './components/ui/button'
import { de } from './de'
import type { components } from './schema'

type User = components['schemas']['User']
const users = '/api/v1/users'
const account = '/api/v1/users/{user_id}'
const input = 'block w-full min-h-12 rounded-lg border border-muted p-2 font-normal'
const batch = z.object({
  addresses: z
    .string()
    .transform((value) =>
      value
        .split(/[,;\n]/)
        .map((s) => s.trim())
        .filter(Boolean),
    )
    .refine((values) => values.length > 0 && values.length <= 100, de.countError),
})
const failure = z.object({
  detail: z.union([
    z.enum(['last_admin', 'proof', 'referenced', 'changed']),
    z.record(z.string(), z.enum(['invalid', 'duplicate'])),
  ]),
})

class Rejection extends Error {}

function check(result: { response: Response; error?: unknown }) {
  if (result.response.ok) return
  const parsed = failure.safeParse(result.error)
  if (!parsed.success) throw new Error(de.failed)
  const detail = parsed.data.detail
  throw new Rejection(
    typeof detail === 'string'
      ? de[detail]
      : Object.entries(detail)
          .map(([index, reason]) => `${Number(index) + 1}: ${de[reason]}`)
          .join(' · '),
  )
}

function useWrite() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (send: () => Promise<{ response: Response; error?: unknown }>) =>
      check(await send()),
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    onSettled: () => client.invalidateQueries({ queryKey: ['session'] }),
  })
}

type Write = { error: Error | null; isSuccess: boolean }
function Feedback({ write }: { write: Write }) {
  if (write.error)
    return (
      <p role="alert" className="text-destructive">
        {write.error instanceof Rejection ? write.error.message : de.failed}
      </p>
    )
  return write.isSuccess && <p role="status">{de.saved}</p>
}

function Invite() {
  const write = useWrite()
  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm({ resolver: zodResolver(batch) })
  return (
    <form
      className="grid gap-3"
      onSubmit={handleSubmit(({ addresses }) =>
        write.mutate(() => api.POST(users, { body: { addresses, name: '', note: '' } }), {
          onSuccess: () => reset(),
        }),
      )}
    >
      <label className="font-semibold">
        {de.addresses}
        <textarea
          className={input}
          aria-describedby="instructions"
          aria-invalid={!!errors.addresses}
          {...register('addresses')}
        />
      </label>
      <p id="instructions" className="text-muted text-sm">
        {de.guidance}
      </p>
      {errors.addresses && <p role="alert">{errors.addresses.message}</p>}
      <Button type="submit" disabled={write.isPending}>
        {de.invite}
      </Button>
      <Feedback write={write} />
    </form>
  )
}

function Account({ user }: { user: User }) {
  const write = useWrite()
  const { register, handleSubmit } = useForm({
    defaultValues: { name: user.name, note: user.note },
  })
  const path = { user_id: user.id }
  const { version, enabled, pending } = user
  const label = user.email ?? `${de.noEmail} · ${user.id}`
  function update(name: string, note: string, active: boolean) {
    write.mutate(() =>
      api.PUT(account, { params: { path }, body: { version, name, note, enabled: active } }),
    )
  }
  return (
    <form onSubmit={handleSubmit(({ name, note }) => update(name, note, enabled))}>
      <fieldset
        disabled={write.isPending}
        className="grid min-w-0 gap-3 border-t border-border pt-3"
      >
        <legend className="max-w-full break-all font-bold">{label}</legend>
        <p>{pending ? de.waiting : enabled ? de.enabled : de.disabled}</p>
        {user.admin && <p>{de.mapped}</p>}
        <label>
          {de.name}
          <input className={input} maxLength={120} {...register('name')} />
        </label>
        <label>
          {de.note}
          <textarea className={input} maxLength={1000} {...register('note')} />
        </label>
        <Button type="submit">{de.save}</Button>
        {!pending && (
          <Button
            variant="outline"
            onClick={() => {
              if (!enabled || window.confirm(`${label}: ${de.suspendWarning}`))
                update(user.name, user.note, !enabled)
            }}
          >
            {enabled ? de.suspend : de.activate}
          </Button>
        )}
        <Button
          variant="outline"
          className="text-destructive"
          onClick={() => {
            if (window.confirm(`${label}: ${pending ? de.withdrawWarning : de.deleteWarning}`))
              write.mutate(() => api.DELETE(account, { params: { path, query: { version } } }))
          }}
        >
          {pending ? de.withdraw : de.remove}
        </Button>
        <Feedback write={write} />
      </fieldset>
    </form>
  )
}

function Directory() {
  const query = useQuery({
    queryKey: ['session', 'users'],
    gcTime: 0,
    retry: false,
    refetchInterval: 30000,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(users, { signal })
      if (!data) throw new Error(de.failed)
      return data
    },
  })
  if (query.isError)
    return (
      <p role="alert">
        {de.failed} <Button onClick={() => query.refetch()}>{de.check}</Button>
      </p>
    )
  if (query.isPending) return <p role="status">{de.loadingUsers}</p>
  return (
    <div className="grid gap-7">
      <Invite />
      {query.data.map((user) => (
        <Account key={`${user.id}:${user.version}`} user={user} />
      ))}
    </div>
  )
}

export function UserManagement() {
  const [open, setOpen] = useState(false)
  return (
    <div className="space-y-5">
      <Button aria-expanded={open} onClick={() => setOpen(!open)}>
        {de.users}
      </Button>
      {open && <Directory />}
    </div>
  )
}
