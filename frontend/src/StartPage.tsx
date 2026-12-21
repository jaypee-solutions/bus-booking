import { useQuery } from '@tanstack/react-query'
import { CalendarCheck, RefreshCw } from 'lucide-react'
import createClient from 'openapi-fetch'
import { Button } from './components/ui/button'
import { de } from './de'
import type { paths } from './schema'

const api = createClient<paths>({ baseUrl: window.location.origin })
const statusTimeoutMs = 10_000

async function getServiceHealth({ signal }: { signal: AbortSignal }) {
  const { data, error, response } = await api.GET('/api/v1/status', {
    signal: AbortSignal.any([signal, AbortSignal.timeout(statusTimeoutMs)]),
  })
  if (response.status === 200 && data?.status === 'healthy') return data.status
  if (response.status === 503 && error?.status === 'unhealthy') return error.status
  return 'unknown' as const
}

export function StartPage() {
  const query = useQuery({
    queryKey: ['service-health'],
    queryFn: getServiceHealth,
    retry: false,
    networkMode: 'always',
  })
  const state = query.isFetching ? 'pending' : query.isError || !query.data ? 'unknown' : query.data
  const [label, detail] = de[state]
  return (
    <main className="mx-auto mt-[clamp(2rem,15vh,10rem)] w-9/10 max-w-xl">
      <header className="mb-7 flex items-center gap-3 text-xl font-bold">
        <CalendarCheck aria-hidden size={36} className="text-primary" />
        Resource Booking
      </header>
      <section className="panel" aria-labelledby="heading">
        <h1 id="heading">{de.title}</h1>
        <output aria-atomic="true" data-state={state}>
          <strong>{label}</strong>
          <span>{detail}</span>
        </output>
        <Button
          type="button"
          aria-disabled={query.isFetching}
          onClick={() => query.refetch({ cancelRefetch: false })}
        >
          <RefreshCw aria-hidden size={20} />
          {de.check}
        </Button>
      </section>
      <footer>
        <a href="#datenschutz">{de.privacy}</a>
        <p id="datenschutz">{de.notice}</p>
      </footer>
    </main>
  )
}
