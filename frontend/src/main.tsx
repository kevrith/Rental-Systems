import { QueryClientProvider } from '@tanstack/react-query'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'

import { AppNotices } from '@/components/AppNotices'
import { queryClient } from '@/lib/query-client'

import App from './App.tsx'
import './index.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
        <AppNotices />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
)
