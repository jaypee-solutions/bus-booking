import { useQuery } from '@tanstack/react-query'
import createClient from 'openapi-fetch'
import { de } from './de'
import type { paths } from './schema'

const api = createClient<paths>({ baseUrl: window.location.origin })

async function getAvailability({ signal }: { signal: AbortSignal }) {
  const { data, error, response } = await api.GET('/api/v1/status', {
    signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
  })
  if (response.status === 200 && data?.status === 'healthy') return data.status
  if (response.status === 503 && error?.status === 'unhealthy') return error.status
  return 'unknown' as const
}

export function StartPage() {
  const query = useQuery({
    queryKey: ['availability'],
    queryFn: getAvailability,
    retry: false,
    networkMode: 'always',
  })
  const state = query.isFetching ? 'pending' : query.isError || !query.data ? 'unknown' : query.data
  const [label, detail] = de[state]
  return (
    <main>
      <header>
        <svg
          aria-hidden="true"
          viewBox="0 0 40 40"
          width="40"
          height="40"
          fill="none"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinecap="round"
          strokeLinejoin="round"
        >
          <rect x="4" y="7" width="32" height="29" rx="6" />
          <path d="M4 16h32M13 4v6M27 4v6M14 25l4 4 8-8" />
        </svg>
        Resource Booking
      </header>
      <section aria-labelledby="heading">
        <h1 id="heading">{de.title}</h1>
        <output aria-atomic="true" data-state={state}>
          <strong>{label}</strong>
          <span>{detail}</span>
        </output>
        <button type="button" disabled={query.isFetching} onClick={() => query.refetch()}>
          <svg
            aria-hidden="true"
            width="20"
            height="20"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            fill="none"
          >
            <path d="M21 12a9 9 0 1 1-3-6.7L21 8m0-6v6h-6" />
          </svg>
          {de.check}
        </button>
      </section>
    </main>
  )
}
