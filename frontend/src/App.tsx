import { useState } from 'react'
import { tokenStore } from './api/client'
import { AuthScreen } from './components/AuthScreen'
import { ChatScreen } from './components/ChatScreen'
import { ProfileScreen } from './components/ProfileScreen'

type View = 'chat' | 'onboarding' | 'profile'

function App() {
  const [token, setToken] = useState(tokenStore.get())
  const [view, setView] = useState<View>('chat')

  const handleAuthenticated = (newToken: string, isNewUser: boolean) => {
    tokenStore.set(newToken)
    setToken(newToken)
    setView(isNewUser ? 'onboarding' : 'chat')
  }

  const handleLogout = () => {
    tokenStore.clear()
    setToken(null)
  }

  if (!token) return <AuthScreen onAuthenticated={handleAuthenticated} />
  if (view !== 'chat') {
    return (
      <ProfileScreen
        mode={view === 'onboarding' ? 'onboarding' : 'edit'}
        onDone={() => setView('chat')}
      />
    )
  }
  return <ChatScreen onLogout={handleLogout} onOpenProfile={() => setView('profile')} />
}

export default App
