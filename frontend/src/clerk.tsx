import { ClerkProvider, useAuth, useClerk } from '@clerk/react'
import { createContext, useContext, type ReactNode } from 'react'

type Auth = {
  configured: boolean
  isLoaded: boolean
  sessionId: string | null
  getToken: () => Promise<string | null>
  signOut: () => Promise<void>
}

const AuthContext = createContext<Auth>({
  configured: false,
  isLoaded: true,
  sessionId: null,
  getToken: async () => null,
  signOut: async () => {},
})

export function useAgroVisionAuth() {
  return useContext(AuthContext)
}

function ClerkSession({ children }: { children: ReactNode }) {
  const { isLoaded, isSignedIn, getToken, sessionId } = useAuth()
  const { signOut } = useClerk()
  return <AuthContext.Provider value={{
    configured: true, isLoaded, getToken, signOut,
    sessionId: isSignedIn ? sessionId : null,
  }}>{children}</AuthContext.Provider>
}

export function Authentication({ children }: { children: ReactNode }) {
  const publishableKey = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY
  if (!publishableKey) return children
  return <ClerkProvider publishableKey={publishableKey} afterSignOutUrl="/">
    <ClerkSession>{children}</ClerkSession>
  </ClerkProvider>
}
