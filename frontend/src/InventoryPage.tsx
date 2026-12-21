import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { type ReactNode, useEffect } from 'react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { Audit } from './Audit'
import { api } from './api'
import { BookingFields } from './BookingFields'
import { Bookings } from './Bookings'
import { Button } from './components/ui/button'
import { de } from './de'
import { Notifications } from './Notifications'
import { PublicationEditor } from './PublicationEditor'
import type { components } from './schema'

type Schema = components['schemas']
type Inventory = Schema['Inventory']
type Item = Schema['Resource']
const resources = '/api/v1/resources'
const itemPath = '/api/v1/resources/{resource_id}'
const key = ['session', 'inventory']
const failure = z.object({
  detail: z.enum(Object.keys(de.inventoryErrors) as (keyof typeof de.inventoryErrors)[]),
})
type Operation = () => Promise<{ response: Response; error?: unknown }>
function useSave() {
  const client = useQueryClient()
  return useMutation({
    networkMode: 'always',
    retry: false,
    gcTime: 0,
    mutationFn: async (send: Operation) => {
      const { response, error } = await send().catch(() => {
        throw new Error(de.inventoryError)
      })
      if (response.ok) return
      if (response.status === 401 || response.status === 403 || response.status >= 500)
        throw new Error(de.inventoryError)
      const result = failure.safeParse(error)
      throw new Error(result.success ? de.inventoryErrors[result.data.detail] : de.invalidResource)
    },
    onSettled: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: key }),
        client.invalidateQueries({ queryKey: ['discovery'] }),
      ]),
  })
}
function options(labels: Record<string, string>) {
  return Object.entries(labels).map(([value, label]) => (
    <option key={value} value={value}>
      {label}
    </option>
  ))
}
const nameRules = { required: true, maxLength: 120, pattern: '[^\\s].*' }
function Defaults({ organization, timezones }: Inventory) {
  const save = useSave()
  const { register, handleSubmit } = useForm({ defaultValues: organization })
  return (
    <form
      className="panel grid gap-4"
      onSubmit={handleSubmit((body) =>
        save.mutate(() => api.PUT('/api/v1/organization', { body })),
      )}
    >
      <h2>{de.organization}</h2>
      <label>
        {de.language}
        <select {...register('language')}>{options(de.locales)}</select>
      </label>
      <label>
        {de.timezone}
        <select {...register('timezone')}>
          {timezones.map((zone) => (
            <option key={zone}>{zone}</option>
          ))}
        </select>
      </label>
      <Button type="submit" disabled={save.isPending}>
        {de.save}
      </Button>
      {save.isError && <p role="alert">{save.error.message}</p>}
    </form>
  )
}
function Types({ types }: Pick<Inventory, 'types'>) {
  const save = useSave()
  const { register, handleSubmit, setValue, reset } = useForm<Schema['NewType']>({
    defaultValues: { template: 'vehicle', name: de.templates.vehicle },
  })
  return (
    <section className="panel grid gap-5">
      <h2>{de.types}</h2>
      <form
        className="grid gap-3"
        onSubmit={handleSubmit((body) =>
          save.mutate(() => api.POST('/api/v1/resource-types', { body }), {
            onSuccess: () => reset(),
          }),
        )}
      >
        <label>
          {de.template}
          <select
            {...register('template', {
              onChange: (event) => {
                const value = event.target.value as Schema['NewType']['template']
                setValue('name', value === 'custom' ? '' : de.templates[value])
              },
            })}
          >
            {options(de.templates)}
          </select>
        </label>
        <label>
          {de.typeName}
          <input {...nameRules} {...register('name')} />
        </label>
        <Button type="submit" disabled={save.isPending}>
          {de.createType}
        </Button>
      </form>
      {types.map((type) => (
        <fieldset
          key={`${type.id}:${type.version}`}
          className="grid min-w-0 gap-3"
          aria-label={type.name}
        >
          <form
            className="grid gap-3 border-t border-border pt-4"
            onSubmit={(event) => {
              event.preventDefault()
              const name = String(new FormData(event.currentTarget).get('name'))
              save.mutate(() =>
                api.PUT('/api/v1/resource-types/{type_id}', {
                  params: { path: { type_id: type.id } },
                  body: { name, version: type.version },
                }),
              )
            }}
          >
            <label>
              {de.typeName} · {de.templates[type.template]}
              <input {...nameRules} name="name" defaultValue={type.name} />
            </label>
            <Button variant="outline" disabled={save.isPending} type="submit">
              {de.save}
            </Button>
          </form>
          <BookingFields scope="type" id={type.id} />
        </fieldset>
      ))}
      {save.isError && <p role="alert">{save.error.message}</p>}
    </section>
  )
}
function Create({ types }: Pick<Inventory, 'types'>) {
  const save = useSave()
  const { register, handleSubmit, reset } = useForm<Schema['NewResource']>()
  return (
    <form
      className="panel grid gap-4"
      onSubmit={handleSubmit((body) =>
        save.mutate(() => api.POST(resources, { body }), { onSuccess: () => reset() }),
      )}
    >
      <h2>{de.createResource}</h2>
      <label>
        {de.type}
        <select {...register('type_id')}>
          {types.map((type) => (
            <option key={type.id} value={type.id}>
              {type.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        {de.resourceName}
        <input {...nameRules} {...register('name')} />
      </label>
      <label>
        {de.slug}
        <input
          required
          maxLength={80}
          pattern="[a-z0-9]+(-[a-z0-9]+)*"
          aria-describedby="slug-hint"
          {...register('slug')}
        />
      </label>
      <p id="slug-hint" className="text-sm text-muted">
        {de.slugHint}
      </p>
      <Button type="submit" disabled={save.isPending}>
        {de.createResource}
      </Button>
      {save.isError && <p role="alert">{save.error.message}</p>}
    </form>
  )
}
function Summary({ item, organization }: { item: Item; organization: Schema['Organization'] }) {
  return (
    <div className="grid gap-1">
      <p>
        {item.type_name} · {de.states[item.state]}
      </p>
      <p>{item.bookable ? de.bookable : de.blocked}</p>
      {item.access_losses > 0 && (
        <p role="status">
          {de.losses}: {item.access_losses}
        </p>
      )}
      <p>
        {de.timezone}: <strong>{item.effective_timezone}</strong>
      </p>
      {item.effective_timezone !== organization.timezone && (
        <p className="rounded-lg bg-accent p-2">
          {de.organization}: {organization.timezone}
        </p>
      )}
    </div>
  )
}
function List({ resources: items, organization, admin }: Inventory) {
  const save = useSave()
  return (
    <section className="panel grid gap-5">
      {items.length === 0 && <p>{de.empty}</p>}
      {items.map((item) => (
        <article key={item.id} className="grid gap-3">
          <h2>
            <a href={`/resources/${item.slug}`}>{item.name}</a>
          </h2>
          <Summary item={item} organization={organization} />
          {admin && item.state !== 'archived' && (
            <Button
              variant="outline"
              disabled={save.isPending}
              onClick={() => {
                if (window.confirm(`${item.name}: ${de.removeWarning}`))
                  save.mutate(() =>
                    api.DELETE(itemPath, {
                      params: { path: { resource_id: item.id }, query: { version: item.version } },
                    }),
                  )
              }}
            >
              {de.removeResource}
            </Button>
          )}
        </article>
      ))}
      {save.isError && <p role="alert">{save.error.message}</p>}
    </section>
  )
}
function Detail({ item, inventory }: { item: Item; inventory: Inventory }) {
  const save = useSave()
  const { register, handleSubmit } = useForm({
    defaultValues: { name: item.name, state: item.state, timezone: item.timezone ?? '' },
  })
  return (
    <section className="panel grid gap-4">
      <h2>{item.name}</h2>
      <Summary item={item} organization={inventory.organization} />
      {item.manageable && item.state !== 'archived' && (
        <form
          className="grid gap-4"
          onSubmit={handleSubmit((values) => {
            if (values.state === 'archived' && !window.confirm(de.archiveWarning)) return
            if (
              item.bookable &&
              (values.state === 'inactive' || values.state === 'draft') &&
              !window.confirm(de.deactivateWarning)
            )
              return
            save.mutate(() =>
              api.PUT(itemPath, {
                params: { path: { resource_id: item.id } },
                body: { ...values, timezone: values.timezone || null, version: item.version },
              }),
            )
          })}
        >
          {inventory.admin && (
            <>
              <label>
                {de.resourceName}
                <input {...nameRules} {...register('name')} />
              </label>
              <label>
                {de.state}
                <select {...register('state')}>{options(de.states)}</select>
              </label>
            </>
          )}
          <label>
            {de.override}
            <select {...register('timezone')}>
              <option value="">
                {de.inherit} · {inventory.organization.timezone}
              </option>
              {inventory.timezones.map((zone) => (
                <option key={zone}>{zone}</option>
              ))}
            </select>
          </label>
          <Button disabled={save.isPending} type="submit">
            {de.save}
          </Button>
          {save.isError && <p role="alert">{save.error.message}</p>}
        </form>
      )}
    </section>
  )
}
export function InventoryPage({ slug, children }: { slug?: string; children?: ReactNode }) {
  useEffect(() => {
    const original = document.title
    document.title = `${de.resources} · Resource Booking`
    return () => {
      document.title = original
    }
  }, [])
  const query = useQuery({
    queryKey: [...key, slug],
    gcTime: 0,
    retry: false,
    networkMode: 'always',
    refetchInterval: 30000,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET(resources, {
        params: { query: { slug } },
        signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
      })
      if (!data) throw new Error(de.inventoryError)
      return data
    },
  })
  const inventory = query.data
  const title = inventory?.admin === false ? de.myResources : de.resources
  const language =
    navigator.languages.find((locale) => Object.hasOwn(de.locales, locale)) ??
    inventory?.organization.language
  return (
    <main
      lang={language}
      className="inventory mx-auto my-10 grid w-9/10 max-w-xl gap-5 wrap-anywhere"
    >
      <nav className="flex flex-wrap gap-4">
        <a href="/">{de.home}</a>
        {slug && <a href="/resources">{title}</a>}
      </nav>
      <h1>{title}</h1>
      {query.isError ? (
        <p role="alert">
          {de.inventoryError} <Button onClick={() => query.refetch()}>{de.check}</Button>
        </p>
      ) : !inventory ? (
        <p role="status">{de.inventoryLoading}</p>
      ) : slug ? (
        <>
          <Detail
            item={inventory.resources[0]}
            key={inventory.resources[0].version}
            inventory={inventory}
          />
          {inventory.resources[0].bookable && (
            <Bookings
              key={inventory.resources[0].id}
              id={inventory.resources[0].id}
              zone={inventory.resources[0].effective_timezone}
            />
          )}
          {children}
          {inventory.resources[0].manageable && (
            <>
              <Audit id={inventory.resources[0].id} />
              <Notifications id={inventory.resources[0].id} />
            </>
          )}
          {inventory.resources[0].manageable && inventory.resources[0].state !== 'archived' && (
            <section className="panel">
              <PublicationEditor id={inventory.resources[0].id} />
            </section>
          )}
          {inventory.admin && inventory.resources[0].state !== 'archived' && (
            <section className="panel">
              <BookingFields scope="resource" id={inventory.resources[0].id} />
            </section>
          )}
        </>
      ) : (
        <>
          <List {...inventory} />
          {inventory.admin && (
            <>
              {inventory.types.length > 0 && <Create types={inventory.types} />}
              <Types types={inventory.types} />
              <Defaults key={inventory.organization.version} {...inventory} />
            </>
          )}
        </>
      )}
    </main>
  )
}
