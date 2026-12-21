import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import { BookingGroups } from './BookingGroups'
import { Button } from './components/ui/button'
import { de } from './de'
import { Permissions } from './Permissions'
import { UserManagement } from './UserManagement'

async function getSession({ signal }: { signal: AbortSignal }) {
  const { data } = await api.GET('/api/v1/session', {
    signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]),
  })
  if (!data) throw new Error(de.unavailable)
  return data
}

export function SessionPanel() {
  const query = useQuery({
    queryKey: ['session'],
    queryFn: getSession,
    retry: false,
    refetchInterval: 30000,
    gcTime: 0,
    networkMode: 'always',
  })
  if (query.isError)
    return (
      <p role="alert" className="mt-5 text-destructive">
        {de.unavailable}
      </p>
    )
  if (query.isPending || query.data.state === 'disabled') return null
  const { state, verified } = query.data
  return (
    <section className="panel mt-5 space-y-4" aria-labelledby="account">
      <h2 id="account" className="font-bold text-lg">
        {de.account}
      </h2>
      {state === 'anonymous' || state === 'expired' ? (
        <>
          {state === 'expired' && <p role="alert">{de.expired}</p>}
          <form action="/login" method="get">
            <Button type="submit">{de.login}</Button>
          </form>
        </>
      ) : (
        <>
          <p>{de[state]}</p>
          {state === 'admin' &&
            (verified ? (
              <p>{de.verified}</p>
            ) : (
              <form method="post" action="/admin/reauthenticate">
                <Button type="submit">{de.verify}</Button>
              </form>
            ))}
          {(state === 'admin' || state === 'assigned') && (
            <a className="block py-3 font-semibold" href="/resources">
              {state === 'admin' ? de.resources : de.myResources}
            </a>
          )}
          {state === 'admin' && (
            <>
              <Permissions />
              <UserManagement />
              <BookingGroups />
            </>
          )}
          <form action="/admin/logout" method="post">
            <Button variant="outline" type="submit">
              {de.logout}
            </Button>
          </form>
        </>
      )}
    </section>
  )
}
