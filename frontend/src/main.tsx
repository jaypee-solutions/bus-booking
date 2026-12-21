import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createRoot } from 'react-dom/client'
import { SessionPanel } from './SessionPanel'
import { StartPage } from './StartPage'
import './style.css'

const root = document.getElementById('root')
if (!root) throw new Error('Missing application root')
createRoot(root).render(
  <QueryClientProvider client={new QueryClient()}>
    <StartPage>
      <SessionPanel />
    </StartPage>
  </QueryClientProvider>,
)
