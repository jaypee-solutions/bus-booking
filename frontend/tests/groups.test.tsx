import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { BookingGroups } from '../src/BookingGroups'
import { de } from '../src/de'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
const view = {
  enabled: true,
  version: 7,
  groups: [
    { id: 'g1', name: 'Trainer', active: true },
    { id: 'g2', name: 'Jugend', active: true },
    { id: 'g3', name: 'Alt', active: false },
  ],
  users: [
    { id: 'u1', label: 'Anna', group_ids: ['g1', 'g2'], default_id: 'g1' },
    { id: 'u2', label: 'Eingeladen · Ben', group_ids: [], default_id: null },
  ],
}
const empty = { enabled: false, version: 1, groups: [], users: [] }
const done = () => new Response(null, { status: 204 })

function open() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <BookingGroups />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByText(de.bookingGroups))
}
async function body(call: number) {
  return (transport.mock.calls[call][0] as Request).json()
}
function confirm(answer: boolean) {
  return vi.spyOn(window, 'confirm').mockReturnValue(answer)
}
afterEach(() => {
  cleanup()
  transport.mockReset()
  vi.restoreAllMocks()
})

test('starts collapsed, drops private data on failure, retries and shows empty states', async () => {
  transport
    .mockResolvedValueOnce(Response.json({}, { status: 401 }))
    .mockResolvedValueOnce(Response.json(empty))
  render(
    <QueryClientProvider client={new QueryClient()}>
      <BookingGroups />
    </QueryClientProvider>,
  )
  expect(screen.queryByText(de.bgGroups)).toBeNull()
  expect(transport).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText(de.bookingGroups))
  screen.getByText(de.bgLoading)
  fireEvent.click(await screen.findByText(de.check))
  await screen.findByText(de.bgNoGroups)
  screen.getByText(de.bgNoUsers)
  screen.getByText(de.bgExplain)
  screen.getByText(de.bgOptional)
  fireEvent.click(screen.getByText(de.bookingGroups))
  expect(screen.queryByText(de.bgNoGroups)).toBeNull()
})

test('enables the requirement directly and confirms before disabling it', async () => {
  transport.mockResolvedValueOnce(Response.json(empty))
  open()
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(await screen.findByText(de.bgRequire))
  await screen.findByText(de.saved)
  expect(await body(1)).toEqual({ version: 1, kind: 'configure', enabled: true })
  screen.getByText(de.bgRequired)
  const ask = confirm(false)
  const disable = await screen.findByText(de.bgUnrequire)
  await waitFor(() => expect((disable as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(disable)
  expect(ask).toHaveBeenCalledWith(de.bgUnrequireWarning)
  expect(transport).toHaveBeenCalledTimes(3)
  ask.mockReturnValue(true)
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(empty))
  fireEvent.click(disable)
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(5))
  expect(await body(3)).toEqual({ version: 7, kind: 'configure', enabled: false })
})

test('creates groups with trimmed names and keeps input on duplicate', async () => {
  transport.mockResolvedValueOnce(Response.json(empty))
  open()
  const name = (await screen.findByLabelText(de.bgGroupName)) as HTMLInputElement
  const create = screen.getByText(de.bgCreate) as HTMLButtonElement
  expect(create.disabled).toBe(true)
  fireEvent.change(name, { target: { value: '  Vorstand ' } })
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'duplicate' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json(empty))
  fireEvent.click(create)
  await screen.findByText(de.bgErrors.duplicate)
  expect(name.value).toBe('  Vorstand ')
  expect(await body(1)).toEqual({ version: 1, kind: 'create', name: 'Vorstand' })
  await waitFor(() => expect(name.disabled).toBe(false))
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(empty))
  fireEvent.click(create)
  await screen.findByText(de.saved)
  expect(screen.queryByText(de.bgErrors.duplicate)).toBeNull()
  expect(name.value).toBe('')
})

test('renames groups only when changed and toggles activity with a confirmation', async () => {
  transport.mockResolvedValueOnce(Response.json(view))
  open()
  const name = (await screen.findByLabelText(`${de.bgGroupName}: Alt`)) as HTMLInputElement
  const rename = screen.getByRole('button', { name: `${de.bgRename}: Alt` }) as HTMLButtonElement
  expect(rename.disabled).toBe(true)
  fireEvent.change(name, { target: { value: ' Neu ' } })
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(rename)
  await screen.findByText(de.saved)
  expect(await body(1)).toEqual({
    version: 7,
    kind: 'update',
    group_id: 'g3',
    name: 'Neu',
    active: false,
  })
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(3))
  const ask = confirm(false)
  const trainer = () => screen.getByRole('button', { name: `${de.bgDeactivate}: Trainer` })
  await waitFor(() => expect((trainer() as HTMLButtonElement).disabled).toBe(false))
  fireEvent.click(trainer())
  expect(ask).toHaveBeenCalledWith(`Trainer: ${de.bgDeactivateWarning}`)
  expect(transport).toHaveBeenCalledTimes(3)
  ask.mockReturnValue(true)
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(trainer())
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(5))
  expect(await body(3)).toEqual({
    version: 7,
    kind: 'update',
    group_id: 'g1',
    name: 'Trainer',
    active: false,
  })
  await waitFor(() => expect((trainer() as HTMLButtonElement).disabled).toBe(false))
  ask.mockClear()
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(screen.getByRole('button', { name: `${de.bgReactivate}: Alt` }))
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(7))
  expect(ask).not.toHaveBeenCalled()
  expect(await body(5)).toEqual({
    version: 7,
    kind: 'update',
    group_id: 'g3',
    name: 'Alt',
    active: true,
  })
})

test('assigns multiple active memberships with a selected default and clears removed defaults', async () => {
  transport.mockResolvedValueOnce(Response.json(view))
  open()
  expect(screen.queryByLabelText(de.bgDefault)).toBeNull()
  const user = (await screen.findByLabelText(de.bgUser)) as HTMLSelectElement
  expect([...user.options].map((option) => option.text)).toEqual([
    de.permChoose,
    'Anna',
    'Eingeladen · Ben',
  ])
  fireEvent.change(user, { target: { value: 'u1' } })
  const preferred = screen.getByLabelText(de.bgDefault) as HTMLSelectElement
  expect(screen.queryByLabelText('Alt')).toBeNull()
  expect(preferred.value).toBe('g1')
  expect([...preferred.options].map((option) => option.text)).toEqual([
    de.bgNoDefault,
    'Trainer',
    'Jugend',
  ])
  // removing a non-default membership keeps the default
  fireEvent.click(screen.getByLabelText('Jugend'))
  expect(preferred.value).toBe('g1')
  // removing the default membership clears it
  fireEvent.click(screen.getByLabelText('Trainer'))
  expect(preferred.value).toBe('')
  fireEvent.click(screen.getByLabelText('Trainer'))
  fireEvent.click(screen.getByLabelText('Jugend'))
  fireEvent.change(preferred, { target: { value: 'g2' } })
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(screen.getByText(de.bgSaveMembers))
  await screen.findByText(de.saved)
  expect(await body(1)).toEqual({
    version: 7,
    kind: 'assign',
    user_id: 'u1',
    group_ids: ['g1', 'g2'],
    default_id: 'g2',
  })
  fireEvent.change(preferred, { target: { value: '' } })
  expect(preferred.value).toBe('')
  await waitFor(() => expect(user.disabled).toBe(false))
  fireEvent.change(user, { target: { value: 'u2' } })
  fireEvent.click(screen.getByLabelText('Jugend'))
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(view))
  fireEvent.click(screen.getByText(de.bgSaveMembers))
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(5))
  expect(await body(3)).toEqual({
    version: 7,
    kind: 'assign',
    user_id: 'u2',
    group_ids: ['g2'],
    default_id: null,
  })
})

test('explains missing active groups and drops a user who disappeared', async () => {
  transport.mockResolvedValueOnce(
    Response.json({ ...view, groups: [view.groups[2]], users: [view.users[1]] }),
  )
  open()
  fireEvent.change(await screen.findByLabelText(de.bgUser), { target: { value: 'u2' } })
  screen.getByText(de.bgNoActive)
  transport.mockResolvedValueOnce(done()).mockResolvedValueOnce(Response.json(empty))
  fireEvent.click(screen.getByText(de.bgSaveMembers))
  await screen.findByText(de.bgNoUsers)
  expect(screen.queryByText(de.bgNoActive)).toBeNull()
})

test('maps conflicts, invalid input and unknown failures to German messages without leaking details', async () => {
  transport.mockResolvedValueOnce(Response.json(empty))
  open()
  const name = (await screen.findByLabelText(de.bgGroupName)) as HTMLInputElement
  const create = screen.getByText(de.bgCreate)
  fireEvent.change(name, { target: { value: 'X' } })
  const outcomes: [Response | Error, string][] = [
    [Response.json({ detail: 'changed' }, { status: 409 }), de.bgErrors.changed],
    [Response.json({ detail: 'private' }, { status: 409 }), de.bgErrors.failed],
    [Response.json({ detail: 'private' }, { status: 422 }), de.bgErrors.invalid],
    [Response.json({ detail: 'private' }, { status: 500 }), de.bgErrors.failed],
    [new TypeError('offline private'), de.bgErrors.failed],
  ]
  for (const [outcome, message] of outcomes) {
    if (outcome instanceof Error) transport.mockRejectedValueOnce(outcome)
    else transport.mockResolvedValueOnce(outcome)
    transport.mockResolvedValueOnce(Response.json(empty))
    fireEvent.click(create)
    await screen.findByText(message)
    expect(screen.queryByText(/private/)).toBeNull()
    await waitFor(() => expect(name.disabled).toBe(false))
  }
})

test('refreshing lists newly invited users while keeping the selection', async () => {
  transport.mockResolvedValueOnce(Response.json(view))
  open()
  const user = (await screen.findByLabelText(de.bgUser)) as HTMLSelectElement
  fireEvent.change(user, { target: { value: 'u1' } })
  transport.mockResolvedValueOnce(
    Response.json({
      ...view,
      users: [
        ...view.users,
        { id: 'u3', label: 'Eingeladen · Cleo', group_ids: [], default_id: null },
      ],
    }),
  )
  fireEvent.click(screen.getByText(de.bgRefresh))
  await waitFor(() => expect(user.options).toHaveLength(4))
  expect(user.value).toBe('u1')
})
