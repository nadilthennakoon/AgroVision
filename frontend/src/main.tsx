import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { BrowserRouter } from 'react-router-dom'
import { App } from './App'
import { Authentication } from './clerk'
import '@fontsource-variable/dm-sans/wght.css'
import './styles.css'

const queries = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: 60_000 } } })

createRoot(document.getElementById('root')!).render(
  <StrictMode><QueryClientProvider client={queries}>
    <Authentication><BrowserRouter><App /></BrowserRouter></Authentication>
  </QueryClientProvider></StrictMode>,
)
