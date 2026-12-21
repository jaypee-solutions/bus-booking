import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { api } from './api'
import { Button } from './components/ui/button'
import { de } from './de'
import { InventoryPage } from './InventoryPage'
import { period } from './period'
import type { components } from './schema'

type Information = components['schemas']['ResourceInformation']
const reads = { gcTime: 0, retry: false, refetchInterval: 30000, networkMode: 'always' } as const

function Failure({ retry }: { retry: () => void }) {
  return (
    <p role="alert" className="panel mt-5">
      {de.discoveryError} <Button onClick={retry}>{de.check}</Button>
    </p>
  )
}

type Heading = 'h2' | 'h3'

function Plan({
  entries,
  zone,
  heading: Title,
}: {
  entries: NonNullable<Information['occupancy']>
  zone: string
  heading: Heading
}) {
  return (
    <div className="grid gap-2">
      <Title className="font-bold">
        {de.plan} · {zone}
      </Title>
      {entries.length === 0 ? (
        <p>{de.noOccupancy}</p>
      ) : (
        <ul className="grid gap-2">
          {entries.map((entry) => (
            <li key={entry.start_utc}>
              {period({ ...entry, timezone: zone })}
              {entry.group && ` · ${entry.group}`}
              {entry.answers.map((answer) => (
                <span className="block" key={answer.label}>
                  {answer.label}:{' '}
                  {typeof answer.value === 'boolean'
                    ? answer.value
                      ? de.bookYes
                      : de.bookNo
                    : answer.value}
                </span>
              ))}
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function Content({ info, heading: Title }: { info: Information; heading: Heading }) {
  return (
    <>
      {info.items.map((item, index) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: Read-only rows can repeat; never expose storage positions.
        <div key={index}>
          <Title className="font-semibold">{de.pubKinds[item.kind]}</Title>
          {item.url ? (
            <a href={item.url} rel="noreferrer">
              {item.text}
            </a>
          ) : (
            <p className="whitespace-pre-wrap">{item.text}</p>
          )}
        </div>
      ))}
      {info.occupancy && <Plan entries={info.occupancy} zone={info.timezone} heading={Title} />}
    </>
  )
}

export function ResourcePage({ slug, inline = false }: { slug: string; inline?: boolean }) {
  const query = useQuery({
    ...reads,
    queryKey: ['discovery', slug],
    queryFn: async ({ signal }) => {
      const { data } = await api.GET('/api/v1/discovery/{slug}', {
        params: { path: { slug } },
        signal,
        cache: 'no-store',
      })
      if (!data) throw new Error(de.discoveryError)
      return data
    },
  })
  const info = query.data
  if (!query.isError && info?.assigned && !inline)
    return (
      <InventoryPage slug={slug}>
        {(info.items.length > 0 || info.occupancy) && (
          <section className="panel grid gap-4">
            <h2>{de.pubItems}</h2>
            <Content info={info} heading="h3" />
          </section>
        )}
      </InventoryPage>
    )
  const body = query.isError ? (
    <Failure retry={() => query.refetch()} />
  ) : !info ? (
    <p>{de.discoveryLoading}</p>
  ) : (
    <section className="panel mt-5 grid gap-4 wrap-anywhere">
      {inline ? (
        <h2 className="text-xl font-bold">
          <a href={`/resources/${info.slug}`}>{info.name}</a>
        </h2>
      ) : (
        <h1 className="text-2xl font-bold text-foreground">{info.name}</h1>
      )}
      <Content info={info} heading={inline ? 'h3' : 'h2'} />
    </section>
  )
  return inline ? (
    body
  ) : (
    <main className="mx-auto my-10 w-9/10 max-w-xl">
      <a href="/">{de.home}</a>
      {body}
    </main>
  )
}

export function Discovery() {
  const [search, setSearch] = useState('')
  const query = useQuery({
    ...reads,
    queryKey: ['discovery'],
    queryFn: async ({ signal }) => {
      const { data } = await api.GET('/api/v1/discovery', { signal, cache: 'no-store' })
      if (!data) throw new Error(de.discoveryError)
      return data
    },
  })
  if (query.isError) return <Failure retry={() => query.refetch()} />
  const entries = query.data
  if (!entries?.length) return null
  if (entries.length === 1) return <ResourcePage slug={entries[0].slug} inline />
  const term = search.trim().toLocaleLowerCase('de')
  const matches = entries.filter((item) => item.name.toLocaleLowerCase('de').includes(term))
  return (
    <section className="panel mt-5 grid gap-3 wrap-anywhere">
      <h2 className="text-xl font-bold">{de.discover}</h2>
      <label>
        {de.findResource}
        <input
          type="search"
          className="block min-h-12 w-full rounded-lg border border-muted p-2"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </label>
      {matches.length === 0 && <p>{de.noMatches}</p>}
      {matches.map((item) => (
        <a className="py-3 font-semibold" key={item.slug} href={`/resources/${item.slug}`}>
          {item.name}
        </a>
      ))}
    </section>
  )
}
