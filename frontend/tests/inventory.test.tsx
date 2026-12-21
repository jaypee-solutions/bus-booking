import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import { de } from '../src/de'
import { InventoryPage } from '../src/InventoryPage'

const transport = vi.hoisted(() => {
  const request = vi.fn<typeof fetch>()
  vi.stubGlobal('fetch', request)
  return request
})
const type = { id: 't', version: 1, name: 'Halle', template: 'room' }
const item = {
  id: 'r',
  version: 1,
  name: 'West',
  slug: 'west',
  type_id: 't',
  type_name: 'Halle',
  state: 'draft',
  timezone: null,
  effective_timezone: 'UTC',
  bookable: false,
  manageable: true,
  access_losses: 0,
}
const inventory = {
  admin: true,
  organization: { language: 'de-DE', timezone: 'UTC', version: 1 },
  timezones: ['UTC', 'Europe/Berlin'],
  resources: [item],
  types: [type],
}
function open(slug?: string) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <InventoryPage slug={slug} />
    </QueryClientProvider>,
  )
}
function button(name: string) {
  return screen.getByRole('button', { name })
}
function change(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
}
function submit(label: string) {
  fireEvent.submit(screen.getByLabelText(label).closest('form') as HTMLFormElement)
}
afterEach(() => {
  cleanup()
  transport.mockReset()
  vi.restoreAllMocks()
})

test('removes private data on access loss, retries reads and shows an empty installation', async () => {
  transport
    .mockResolvedValueOnce(Response.json({}, { status: 403 }))
    .mockResolvedValueOnce(Response.json({ ...inventory, types: [], resources: [] }))
  open()
  screen.getByText(de.inventoryLoading)
  await screen.findByRole('alert')
  fireEvent.click(button(de.check))
  await screen.findByText(de.empty)
  expect(screen.queryByLabelText(de.slug)).toBeNull()
  change(de.language, 'de-CH')
  transport
    .mockResolvedValueOnce(Response.json({}, { status: 422 }))
    .mockResolvedValueOnce(Response.json(inventory))
  submit(de.language)
  await screen.findByText(de.invalidResource)
  expect(await (transport.mock.calls[2][0] as Request).json()).toEqual({
    ...inventory.organization,
    language: 'de-CH',
  })
})

test('uses the organization locale when the browser language is unsupported and hides revoked data', async () => {
  vi.spyOn(navigator, 'languages', 'get').mockReturnValue(['fr'])
  transport.mockResolvedValueOnce(Response.json(inventory))
  open()
  await screen.findByText('West')
  expect(screen.getByRole('main').lang).toBe('de-DE')
  transport
    .mockResolvedValueOnce(Response.json({}, { status: 403 }))
    .mockResolvedValueOnce(Response.json({}, { status: 403 }))
  submit(de.language)
  await screen.findByText(de.inventoryError)
  expect(screen.queryByText('West')).toBeNull()
})

test('uses editable template names, creates a custom type and handles collisions', async () => {
  transport.mockResolvedValueOnce(Response.json(inventory))
  open()
  await screen.findByText('West')
  change(de.template, 'room')
  expect((screen.getByLabelText(de.typeName) as HTMLInputElement).value).toBe(de.templates.room)
  change(de.template, 'custom')
  change(de.typeName, 'Platz')
  transport
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(Response.json(inventory))
  submit(de.typeName)
  await waitFor(() =>
    expect((screen.getByLabelText(de.typeName) as HTMLInputElement).value).toBe(
      de.templates.vehicle,
    ),
  )
  expect(await (transport.mock.calls[1][0] as Request).json()).toEqual({
    template: 'custom',
    name: 'Platz',
  })
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'duplicate_type' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json(inventory))
  submit(`${de.typeName} · ${de.templates.room}`)
  await screen.findByText(de.inventoryErrors.duplicate_type)
})

test('preserves invalid slugs for correction and only deletes on confirmation', async () => {
  transport.mockResolvedValueOnce(Response.json(inventory))
  open()
  await screen.findByText('West')
  change(de.resourceName, 'Ost')
  change(de.slug, 'west')
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'reserved' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json(inventory))
  submit(de.slug)
  await screen.findByText(de.inventoryErrors.reserved)
  expect(screen.getByDisplayValue('west')).toBeTruthy()
  change(de.slug, 'ost')
  transport
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(Response.json(inventory))
  submit(de.slug)
  await waitFor(() => expect(screen.queryByDisplayValue('ost')).toBeNull())
  vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true)
  fireEvent.click(button(de.removeResource))
  expect(transport).toHaveBeenCalledTimes(5)
  transport
    .mockRejectedValueOnce(new Error('private'))
    .mockResolvedValueOnce(Response.json(inventory))
  fireEvent.click(button(de.removeResource))
  await screen.findByText(de.inventoryError)
  expect(screen.queryByText('private')).toBeNull()
})

test.each(['list', 'manager', 'booker'])('limits scoped controls: %s', async (mode) => {
  transport.mockResolvedValueOnce(
    Response.json({
      ...inventory,
      admin: false,
      types: [],
      resources: [
        {
          ...item,
          state: 'active',
          bookable: true,
          manageable: mode !== 'booker',
          access_losses: mode === 'manager' ? 2 : 0,
        },
      ],
    }),
  )
  open(mode === 'list' ? undefined : 'west')
  await screen.findByText('West')
  screen.getByRole('heading', { name: de.myResources })
  expect(screen.queryByText(de.removeResource)).toBeNull()
  expect(screen.queryByLabelText(de.language)).toBeNull()
  expect(screen.queryByLabelText(de.state)).toBeNull()
  expect(Boolean(screen.queryByLabelText(de.override))).toBe(mode === 'manager')
  expect(Boolean(screen.queryByText(`${de.losses}: 2`))).toBe(mode === 'manager')
})

test('shows timezone differences, confirms lifecycle changes and makes archive read-only', async () => {
  const active = {
    ...item,
    state: 'active',
    bookable: true,
    timezone: 'Europe/Berlin',
    effective_timezone: 'Europe/Berlin',
    version: 2,
  }
  transport.mockResolvedValueOnce(Response.json(inventory))
  open('west')
  await screen.findByText(de.blocked)
  change(de.state, 'active')
  change(de.override, 'Europe/Berlin')
  transport
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(Response.json({ ...inventory, resources: [active] }))
  submit(de.state)
  await screen.findByText(de.bookable)
  screen.getByText(`${de.organization}: UTC`)
  const confirm = vi
    .spyOn(window, 'confirm')
    .mockReturnValueOnce(false)
    .mockReturnValueOnce(false)
    .mockReturnValue(true)
  change(de.state, 'inactive')
  submit(de.state)
  await waitFor(() => expect(confirm).toHaveBeenCalledWith(de.deactivateWarning))
  change(de.state, 'archived')
  submit(de.state)
  await waitFor(() => expect(confirm).toHaveBeenCalledWith(de.archiveWarning))
  expect(transport).toHaveBeenCalledTimes(3)
  change(de.override, '')
  transport
    .mockResolvedValueOnce(Response.json({ detail: 'commitments' }, { status: 409 }))
    .mockResolvedValueOnce(Response.json({ ...inventory, resources: [active] }))
  submit(de.state)
  await screen.findByText(de.inventoryErrors.commitments)
  expect(await (transport.mock.calls[3][0] as Request).json()).toEqual({
    name: 'West',
    version: 2,
    state: 'archived',
    timezone: null,
  })
  transport
    .mockResolvedValueOnce(new Response(null, { status: 204 }))
    .mockResolvedValueOnce(
      Response.json({ ...inventory, resources: [{ ...item, state: 'archived', version: 3 }] }),
    )
  submit(de.state)
  await waitFor(() => expect(screen.queryByLabelText(de.state)).toBeNull())
})
