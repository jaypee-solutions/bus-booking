import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type FormEvent, type ReactNode, useState } from 'react'
import { z } from 'zod'
import { api } from './api'
import { Button } from './components/ui/button'
import { de } from './de'
import type { components, paths } from './schema'

type View = components['schemas']['PermissionsView']
type Change = NonNullable<
  paths['/api/v1/permissions']['post']['requestBody']
>['content']['application/json']
type Role = keyof typeof de.permRoles
type Send = (body: Change, onSuccess?: () => void) => void
type Named = { id: string; label: string }

const path = '/api/v1/permissions'
const field = 'block w-full min-w-0 min-h-12 rounded-lg border border-muted p-2 font-normal'
const proof = z.object({ detail: z.literal('proof') })

class Rejection extends Error {}

function useChange() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (body: Change) => {
      const { response, error } = await api.POST(path, { body })
      if (response.ok) return
      if (response.status === 403 && proof.safeParse(error).success) throw new Rejection(de.proof)
      throw new Error(de.permFailed)
    },
    retry: false,
    networkMode: 'always',
    gcTime: 0,
    onSettled: () => client.invalidateQueries({ queryKey: ['session'] }),
  })
}

function labels(items: Named[]) {
  const map = new Map(items.map(({ id, label }) => [id, label]))
  return (id: string) => map.get(id) ?? id
}

function Select({
  label,
  value,
  onChange,
  children,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  children: ReactNode
}) {
  return (
    <label className="block font-semibold">
      {label}
      <select
        className={field}
        required
        value={value}
        onChange={(event) => onChange(event.target.value)}
      >
        <option value="">{de.permChoose}</option>
        {children}
      </select>
    </label>
  )
}

function submit(action: () => void) {
  return (event: FormEvent) => {
    event.preventDefault()
    action()
  }
}

function Group({ view, group, send }: { view: View; group: Named; send: Send }) {
  const [user, setUser] = useState('')
  const [provider, setProvider] = useState('')
  const userName = labels(view.users)
  const members = view.members.filter((member) => member.group_id === group.id)
  const mappings = view.mappings.filter((mapping) => mapping.group_id === group.id)
  const manual = new Set(
    members.filter((member) => member.source === 'manual').map((member) => member.user_id),
  )
  return (
    <fieldset className="grid min-w-0 gap-3 border-t border-border pt-3">
      <legend className="max-w-full break-all font-bold">{group.label}</legend>
      <h4 className="font-semibold">{de.permMembers}</h4>
      {members.length === 0 ? (
        <p>{de.permNoMembers}</p>
      ) : (
        <ul className="grid gap-2">
          {members.map((member) => (
            <li key={`${member.user_id}:${member.source}`} className="flex flex-wrap gap-2">
              <span className="break-all">{userName(member.user_id)}</span>
              {member.source === 'provider' ? (
                <span>{de.permProvider}</span>
              ) : (
                <>
                  <span>{de.permManual}</span>
                  <Button
                    type="button"
                    variant="outline"
                    aria-label={`${de.permRemoveMember}: ${userName(member.user_id)} · ${group.label}`}
                    onClick={() =>
                      send({
                        kind: 'member',
                        group_id: group.id,
                        user_id: member.user_id,
                        remove: true,
                      })
                    }
                  >
                    {de.permRemoveMember}
                  </Button>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      <form
        className="grid gap-2"
        onSubmit={submit(() =>
          send({ kind: 'member', group_id: group.id, user_id: user, remove: false }, () =>
            setUser(''),
          ),
        )}
      >
        <Select label={`${de.permUser}: ${group.label}`} value={user} onChange={setUser}>
          {view.users
            .filter((candidate) => !manual.has(candidate.id))
            .map((candidate) => (
              <option key={candidate.id} value={candidate.id}>
                {candidate.label}
              </option>
            ))}
        </Select>
        <Button type="submit" disabled={!user}>
          {de.permAddMember}
          <span className="sr-only">: {group.label}</span>
        </Button>
      </form>
      <h4 className="font-semibold">{de.permMappings}</h4>
      {mappings.length === 0 ? (
        <p>{de.permNoMappings}</p>
      ) : (
        <ul className="grid gap-2">
          {mappings.map((mapping) => (
            <li key={mapping.provider} className="flex flex-wrap gap-2">
              <span className="break-all">{mapping.provider}</span>
              <Button
                type="button"
                variant="outline"
                aria-label={`${de.permRemoveMapping}: ${mapping.provider} · ${group.label}`}
                onClick={() =>
                  send({
                    kind: 'mapping',
                    group_id: group.id,
                    provider: mapping.provider,
                    remove: true,
                  })
                }
              >
                {de.permRemoveMapping}
              </Button>
            </li>
          ))}
        </ul>
      )}
      <form
        className="grid gap-2"
        onSubmit={submit(() =>
          send(
            { kind: 'mapping', group_id: group.id, provider: provider.trim(), remove: false },
            () => setProvider(''),
          ),
        )}
      >
        <label className="block font-semibold">
          {`${de.permProviderGroup}: ${group.label}`}
          <input
            className={field}
            maxLength={200}
            value={provider}
            onChange={(event) => setProvider(event.target.value)}
          />
        </label>
        <Button type="submit" disabled={!provider.trim()}>
          {de.permAddMapping}
          <span className="sr-only">: {group.label}</span>
        </Button>
      </form>
    </fieldset>
  )
}

function Grants({ view, send }: { view: View; send: Send }) {
  const [role, setRole] = useState<Role>('booker')
  const [resource, setResource] = useState('')
  const [subject, setSubject] = useState('')
  const userName = labels(view.users)
  const groupName = labels(view.groups)
  const resourceName = labels(view.resources)
  const prefix = { user: 'user:', group: 'group:' }
  const isUser = subject.startsWith(prefix.user)
  function authority(resourceId: string) {
    const rows = new Map<string, { user: string; role: Role; via: string | null }>()
    for (const grant of view.grants.filter((item) => item.resource_id === resourceId)) {
      if (grant.user_id !== null) {
        const row = { user: grant.user_id, role: grant.role, via: null }
        rows.set(`${row.user}:${row.role}:`, row)
        continue
      }
      for (const member of view.members.filter((item) => item.group_id === grant.group_id)) {
        const row = { user: member.user_id, role: grant.role, via: grant.group_id }
        rows.set(`${row.user}:${row.role}:${row.via}`, row)
      }
    }
    return [...rows.entries()]
  }
  return (
    <div className="grid gap-5">
      <h3 className="font-bold">{de.permGrants}</h3>
      <form
        className="grid gap-2"
        onSubmit={submit(() =>
          send(
            {
              kind: 'grant',
              role,
              resource_id: resource,
              user_id: isUser ? subject.slice(prefix.user.length) : null,
              group_id: isUser ? null : subject.slice(prefix.group.length),
              remove: false,
            },
            () => {
              setResource('')
              setSubject('')
            },
          ),
        )}
      >
        <label className="block font-semibold">
          {de.permRole}
          <select
            className={field}
            value={role}
            onChange={(event) => setRole(event.target.value as Role)}
          >
            {(Object.keys(de.permRoles) as Role[]).map((key) => (
              <option key={key} value={key}>
                {de.permRoles[key]}
              </option>
            ))}
          </select>
        </label>
        <Select label={de.permResource} value={resource} onChange={setResource}>
          {view.resources.map((item) => (
            <option key={item.id} value={item.id}>
              {item.label}
            </option>
          ))}
        </Select>
        <Select label={de.permSubject} value={subject} onChange={setSubject}>
          <optgroup label={de.permSubjectUser}>
            {view.users.map((item) => (
              <option key={item.id} value={`${prefix.user}${item.id}`}>
                {item.label}
              </option>
            ))}
          </optgroup>
          <optgroup label={de.permSubjectGroup}>
            {view.groups.map((item) => (
              <option key={item.id} value={`${prefix.group}${item.id}`}>
                {item.label}
              </option>
            ))}
          </optgroup>
        </Select>
        <Button type="submit" disabled={!resource || !subject}>
          {de.permAddGrant}
        </Button>
      </form>
      {view.resources.map((item) => (
        <fieldset key={item.id} className="grid min-w-0 gap-3 border-t border-border pt-3">
          <legend className="max-w-full break-all font-bold">{item.label}</legend>
          <h4 className="font-semibold">{de.permDirectGrants}</h4>
          <ul className="grid gap-2">
            {view.grants
              .filter((grant) => grant.resource_id === item.id)
              .map((grant) => {
                const holder = grant.user_id
                  ? `${de.permSubjectUser}: ${userName(grant.user_id)}`
                  : `${de.permSubjectGroup}: ${groupName(grant.group_id as string)}`
                return (
                  <li
                    key={`${grant.user_id}:${grant.group_id}:${grant.role}`}
                    className="flex flex-wrap gap-2"
                  >
                    <span className="break-all">
                      {holder} · {de.permRoles[grant.role]}
                    </span>
                    <Button
                      type="button"
                      variant="outline"
                      aria-label={`${de.permRemoveGrant}: ${holder} · ${de.permRoles[grant.role]} · ${resourceName(item.id)}`}
                      onClick={() => send({ kind: 'grant', ...grant, remove: true })}
                    >
                      {de.permRemoveGrant}
                    </Button>
                  </li>
                )
              })}
          </ul>
          <h4 className="font-semibold">{de.permEffective}</h4>
          <ul className="grid gap-1">
            {authority(item.id).map(([key, row]) => (
              <li key={key} className="break-all">
                {userName(row.user)} · {de.permRoles[row.role]} ·{' '}
                {row.via === null ? de.permDirect : `${de.permViaGroup} ${groupName(row.via)}`}
              </li>
            ))}
          </ul>
        </fieldset>
      ))}
    </div>
  )
}

function Directory() {
  const [name, setName] = useState('')
  const write = useChange()
  const query = useQuery({
    queryKey: ['session', 'permissions'],
    gcTime: 0,
    retry: false,
    refetchInterval: 30000,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(path, { signal })
      if (!data) throw new Error(de.permLoadError)
      return data
    },
  })
  const send: Send = (body, onSuccess) => write.mutate(body, { onSuccess })
  if (query.isError)
    return (
      <p role="alert">
        {de.permLoadError} <Button onClick={() => query.refetch()}>{de.check}</Button>
      </p>
    )
  if (query.isPending) return <p role="status">{de.permLoading}</p>
  const view = {
    ...query.data,
    users: query.data.users.map((user) => ({
      ...user,
      label:
        user.status === 'active' ? user.label : `${de.permStatus[user.status]} · ${user.label}`,
    })),
  }
  return (
    <fieldset
      disabled={write.isPending}
      className="grid min-w-0 grid-cols-1 gap-7 border-0 p-0 wrap-anywhere"
    >
      <form
        className="grid gap-2"
        onSubmit={submit(() => send({ kind: 'group', name: name.trim() }, () => setName('')))}
      >
        <label className="block font-semibold">
          {de.permGroupName}
          <input
            className={field}
            maxLength={120}
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </label>
        <Button type="submit" disabled={!name.trim()}>
          {de.permCreateGroup}
        </Button>
      </form>
      {write.error && (
        <p role="alert" className="text-destructive">
          {write.error instanceof Rejection ? write.error.message : de.permFailed}
        </p>
      )}
      {write.isSuccess && <p role="status">{de.saved}</p>}
      <h3 className="font-bold">{de.permGroups}</h3>
      {view.groups.length === 0 && <p>{de.permNoGroups}</p>}
      {view.groups.map((group) => (
        <Group key={group.id} view={view} group={group} send={send} />
      ))}
      <Grants view={view} send={send} />
    </fieldset>
  )
}

export function Permissions() {
  const [open, setOpen] = useState(false)
  return (
    <div className="space-y-5">
      <Button aria-expanded={open} onClick={() => setOpen(!open)}>
        {de.permissions}
      </Button>
      {open && <Directory />}
    </div>
  )
}
