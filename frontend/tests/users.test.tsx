import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { de } from '../src/de'
import { UserManagement } from '../src/UserManagement'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
const invited = {
  id: '123',
  name: 'Guest',
  note: '',
  pending: true,
  enabled: true,
  admin: false,
  email: 'guest@example.org',
  version: 1,
}
const active = { ...invited, pending: false, admin: true, email: null }
function open() {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <UserManagement />
    </QueryClientProvider>,
  )
  fireEvent.click(screen.getByText(de.users))
}
afterEach(() => {
  cleanup()
  transport.mockReset()
  vi.restoreAllMocks()
})

test('removes private data on failure and permits retry', async () => {
  transport
    .mockResolvedValueOnce(Response.json({}, { status: 401 }))
    .mockResolvedValueOnce(Response.json([active]))
  open()
  screen.getByText(de.loadingUsers)
  fireEvent.click(await screen.findByText(de.check))
  await screen.findByText(de.mapped)
  fireEvent.click(screen.getByText(de.users))
  expect(screen.queryByText(de.mapped)).toBeNull()
})

test('explains invalid entries, preserves input and clears only a successful batch', async () => {
  transport.mockResolvedValueOnce(Response.json([]))
  open()
  const field = (await screen.findByLabelText(de.addresses)) as HTMLTextAreaElement
  fireEvent.click(screen.getByText(de.invite))
  await screen.findByText(de.countError)
  fireEvent.change(field, { target: { value: 'broken; a@example.org, A@example.org' } })
  transport
    .mockResolvedValueOnce(
      Response.json({ detail: { 0: 'invalid', 2: 'duplicate' } }, { status: 422 }),
    )
    .mockResolvedValueOnce(Response.json([]))
  fireEvent.click(screen.getByText(de.invite))
  await screen.findByText(`1: ${de.invalid} · 3: ${de.duplicate}`)
  expect(field.value).toContain('broken')
  fireEvent.change(field, { target: { value: ' guest@example.org\n' } })
  transport
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(Response.json([invited]))
  fireEvent.click(screen.getByText(de.invite))
  await screen.findByText(de.saved)
  expect(field.value).toBe('')
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  fireEvent.click(screen.getByText(de.withdraw))
  expect(confirm).toHaveBeenCalledWith(`${invited.email}: ${de.withdrawWarning}`)
  transport
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(Response.json([]))
  fireEvent.click(screen.getByText(de.withdraw))
  await waitFor(() => expect(screen.queryByText(de.waiting)).toBeNull())
})

test('checks confirmations, rejects losing the last admin and handles unknown errors', async () => {
  transport.mockResolvedValueOnce(Response.json([active]))
  open()
  await screen.findByText(de.enabled)
  vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
  fireEvent.click(screen.getByText(de.suspend))
  expect(transport).toHaveBeenCalledTimes(1)
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'last_admin' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json([active]))
  fireEvent.click(screen.getByText(de.suspend))
  await screen.findByText(de.last_admin)
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'private' }, { status: 503 }))
    .mockResolvedValueOnce(Response.json([active]))
  fireEvent.click(screen.getByText(de.remove))
  await screen.findByText(de.failed)
  expect(screen.queryByText('private')).toBeNull()
})

test('edits a suspended profile without activating and requires proof for activation', async () => {
  const suspended = { ...invited, pending: false, enabled: false }
  transport.mockResolvedValueOnce(Response.json([suspended]))
  open()
  await screen.findByText(de.disabled)
  fireEvent.change(screen.getByLabelText(de.name), { target: { value: 'New' } })
  const updated = { ...suspended, name: 'New', version: 2 }
  transport
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(Response.json([updated]))
  fireEvent.click(screen.getByText(de.save))
  await waitFor(() => expect(transport).toHaveBeenCalledTimes(3))
  expect(await (transport.mock.calls[1][0] as Request).json()).toEqual({
    name: 'New',
    note: '',
    enabled: false,
    version: 1,
  })
  await waitFor(() =>
    expect(screen.getByLabelText(de.name).closest('fieldset')?.disabled).toBe(false),
  )
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'proof' }, { status: 403 }))
    .mockResolvedValueOnce(Response.json([updated]))
  fireEvent.click(screen.getByText(de.activate))
  await screen.findByText(de.proof)
})
