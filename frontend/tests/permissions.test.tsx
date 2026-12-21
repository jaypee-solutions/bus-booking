import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { de } from '../src/de'
import { Permissions } from '../src/Permissions'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
const view = {
  users: [
    { id: 'u1', label: 'Anna', status: 'active' },
    { id: 'u2', label: 'Ben', status: 'active' },
    { id: 'u3', label: 'Max', status: 'suspended' },
  ],
  resources: [
    { id: 'r1', label: 'Sportbus' },
    { id: 'r2', label: 'Halle' },
  ],
  groups: [
    { id: 'g1', label: 'Trainer' },
    { id: 'g2', label: 'Leer' },
  ],
  members: [
    { group_id: 'g1', user_id: 'u1', source: 'manual' },
    { group_id: 'g1', user_id: 'u1', source: 'provider' },
    { group_id: 'g1', user_id: 'gone', source: 'provider' },
  ],
  mappings: [{ group_id: 'g1', provider: 'trainer-oidc' }],
  grants: [
    { role: 'booker', resource_id: 'r1', user_id: 'u2', group_id: null },
    { role: 'manager', resource_id: 'r1', user_id: null, group_id: 'g1' },
  ],
}
const empty = { users: [], resources: [], groups: [], members: [], mappings: [], grants: [] }
const done = () => new Response(null, { status: 204 })

function open() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <Permissions />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByText(de.permissions))
}
function section(legend: string) {
  const found = screen.getByText(legend, { selector: 'legend' }).closest('fieldset')
  if (!found) throw new Error(legend)
  return found
}
async function body(call: number) {
  return (transport.mock.calls[call][0] as Request).json()
}
afterEach(() => {
  cleanup()
  transport.mockReset()
})

test('drops private data on failure, retries and shows empty state', async () => {
  transport
    .mockResolvedValueOnce(Response.json({}, { status: 401 }))
    .mockResolvedValueOnce(Response.json(empty))
  open()
  screen.getByText(de.permLoading)
  fireEvent.click(await screen.findByText(de.check))
  await screen.findByText(de.permNoGroups)
  expect(screen.getByLabelText(de.permGroupName)).toBeTruthy()
  fireEvent.click(screen.getByText(de.permissions))
  expect(screen.queryByText(de.permNoGroups)).toBeNull()
})

test('shows readonly provider members and inherited authority explicitly', async () => {
  transport.mockResolvedValueOnce(Response.json(view))
  open()
  await screen.findAllByText(de.permMembers)
  const group = section('Trainer')
  expect(within(group).getAllByText(de.permProvider)).toHaveLength(2)
  expect(
    within(group).getAllByRole('button', { name: new RegExp(de.permRemoveMember) }),
  ).toHaveLength(1)
  expect(within(group).getByText('gone')).toBeTruthy()
  expect(within(group).getByText('trainer-oidc')).toBeTruthy()
  const resource = section('Sportbus')
  const inherited = `${de.permViaGroup} Trainer`
  expect(within(resource).getByText(`Anna · ${de.permRoles.manager} · ${inherited}`)).toBeTruthy()
  expect(within(resource).getByText(`gone · ${de.permRoles.manager} · ${inherited}`)).toBeTruthy()
  expect(within(resource).getByText(`Ben · ${de.permRoles.booker} · ${de.permDirect}`)).toBeTruthy()
  expect(
    within(resource).getAllByText(`${de.permSubjectGroup}: Trainer · ${de.permRoles.manager}`),
  ).toHaveLength(1)
})

test('creates groups, trims names and only clears on success', async () => {
  transport.mockResolvedValueOnce(Response.json(empty))
  open()
  const name = (await screen.findByLabelText(de.permGroupName)) as HTMLInputElement
  const create = screen.getByText(de.permCreateGroup) as HTMLButtonElement
  expect(create.disabled).toBe(true)
  fireEvent.change(name, { target: { value: '  Vorstand ' } })
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'private' }, { status: 500 }))
    .mockResolvedValueOnce(Response.json(empty))
  fireEvent.click(create)
  await screen.findByText(de.permFailed)
  expect(screen.queryByText('private')).toBeNull()
  expect(name.value).toBe('  Vorstand ')
  expect(await body(1)).toEqual({ kind: 'group', name: 'Vorstand' })
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(empty))
  fireEvent.click(create)
  await screen.findByText(de.saved)
  expect(name.value).toBe('')
})

test('adds and removes manual members, hiding existing manual members', async () => {
  transport.mockResolvedValueOnce(Response.json(view))
  open()
  const select = (await screen.findByLabelText(`${de.permUser}: Trainer`)) as HTMLSelectElement
  expect([...select.options].map((option) => option.text)).toEqual([
    de.permChoose,
    'Ben',
    'Gesperrt · Max',
  ])
  const add = screen.getByRole('button', {
    name: `${de.permAddMember}: Trainer`,
  }) as HTMLButtonElement
  expect(add.disabled).toBe(true)
  fireEvent.change(select, { target: { value: 'u2' } })
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(add)
  await screen.findByText(de.saved)
  expect(await body(1)).toEqual({ kind: 'member', group_id: 'g1', user_id: 'u2', remove: false })
  expect(select.value).toBe('')
  await waitFor(() =>
    expect((screen.getByLabelText(de.permGroupName) as HTMLInputElement).disabled).toBe(false),
  )
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(screen.getByRole('button', { name: `${de.permRemoveMember}: Anna · Trainer` }))
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(5))
  expect(await body(3)).toEqual({ kind: 'member', group_id: 'g1', user_id: 'u1', remove: true })
})

test('adds and removes mappings', async () => {
  transport.mockResolvedValueOnce(Response.json(view))
  open()
  const input = (await screen.findByLabelText(`${de.permProviderGroup}: Leer`)) as HTMLInputElement
  const add = screen.getByRole('button', {
    name: `${de.permAddMapping}: Leer`,
  }) as HTMLButtonElement
  expect(add.disabled).toBe(true)
  expect(screen.getByText(de.permNoMembers)).toBeTruthy()
  expect(screen.getByText(de.permNoMappings)).toBeTruthy()
  fireEvent.change(input, { target: { value: ' ops ' } })
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(add)
  await screen.findByText(de.saved)
  expect(await body(1)).toEqual({ kind: 'mapping', group_id: 'g2', provider: 'ops', remove: false })
  expect(input.value).toBe('')
  await waitFor(() => expect(input.disabled).toBe(false))
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(
    screen.getByRole('button', { name: `${de.permRemoveMapping}: trainer-oidc · Trainer` }),
  )
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(5))
  expect(await body(3)).toEqual({
    kind: 'mapping',
    group_id: 'g1',
    provider: 'trainer-oidc',
    remove: true,
  })
})

test('grants to users and groups and revokes both kinds', async () => {
  transport.mockResolvedValueOnce(Response.json(view))
  open()
  const resource = (await screen.findByLabelText(de.permResource)) as HTMLSelectElement
  const subject = screen.getByLabelText(de.permSubject) as HTMLSelectElement
  const add = screen.getByText(de.permAddGrant) as HTMLButtonElement
  expect(add.disabled).toBe(true)
  fireEvent.change(resource, { target: { value: 'r2' } })
  expect(add.disabled).toBe(true)
  fireEvent.change(subject, { target: { value: 'group:g2' } })
  fireEvent.change(screen.getByLabelText(de.permRole), { target: { value: 'manager' } })
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(add)
  await screen.findByText(de.saved)
  expect(await body(1)).toEqual({
    kind: 'grant',
    role: 'manager',
    resource_id: 'r2',
    user_id: null,
    group_id: 'g2',
    remove: false,
  })
  expect(resource.value + subject.value).toBe('')
  await waitFor(() => expect(add.disabled).toBe(true))
  fireEvent.change(resource, { target: { value: 'r1' } })
  fireEvent.change(subject, { target: { value: 'user:u1' } })
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(add)
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(5))
  expect(await body(3)).toEqual({
    kind: 'grant',
    role: 'manager',
    resource_id: 'r1',
    user_id: 'u1',
    group_id: null,
    remove: false,
  })
  await waitFor(() => expect(add.closest('fieldset')?.disabled).toBe(false))
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(
    screen.getByRole('button', {
      name: `${de.permRemoveGrant}: ${de.permSubjectGroup}: Trainer · ${de.permRoles.manager} · Sportbus`,
    }),
  )
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(7))
  expect(await body(5)).toEqual({
    kind: 'grant',
    role: 'manager',
    resource_id: 'r1',
    user_id: null,
    group_id: 'g1',
    remove: true,
  })
})

test('asks for fresh proof on 403 proof and keeps other 403 generic', async () => {
  transport.mockResolvedValueOnce(Response.json(empty))
  open()
  fireEvent.change(await screen.findByLabelText(de.permGroupName), { target: { value: 'A' } })
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'proof' }, { status: 403 }))
    .mockResolvedValueOnce(Response.json(empty))
  fireEvent.click(screen.getByText(de.permCreateGroup))
  await screen.findByText(de.proof)
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(3))
  await waitFor(() =>
    expect((screen.getByLabelText(de.permGroupName) as HTMLInputElement).disabled).toBe(false),
  )
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'proof' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json(empty))
  fireEvent.click(screen.getByText(de.permCreateGroup))
  await screen.findByText(de.permFailed)
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(5))
  await waitFor(() =>
    expect((screen.getByLabelText(de.permGroupName) as HTMLInputElement).disabled).toBe(false),
  )
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'other' }, { status: 403 }))
    .mockResolvedValueOnce(Response.json(empty))
  fireEvent.click(screen.getByText(de.permCreateGroup))
  await screen.findByText(de.permFailed)
})
