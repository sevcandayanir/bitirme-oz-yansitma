import { useState } from 'react'
import { tokenStore } from './api/client'
import { AuthScreen } from './components/AuthScreen'
import { ChatScreen } from './components/ChatScreen'
import { ProfileScreen } from './components/ProfileScreen'

type View = 'chat' | 'onboarding' | 'profile'

function App() {
  const [token, setToken] = useState(tokenStore.get())
  const [view, setView] = useState<View>('chat')
  const [accountDeleted, setAccountDeleted] = useState(false)

  const handleAuthenticated = (newToken: string, isNewUser: boolean) => {
    tokenStore.set(newToken)
    setToken(newToken)
    setAccountDeleted(false)
    setView(isNewUser ? 'onboarding' : 'chat')
  }

  const handleLogout = () => {
    tokenStore.clear()
    setToken(null)
  }

  const handleAccountDeleted = () => {
    handleLogout()
    setAccountDeleted(true)
    window.scrollTo(0, 0) // profil sayfasının altındaki düğmeden gelindi
  }

  if (!token) {
    return <AuthScreen onAuthenticated={handleAuthenticated} accountDeleted={accountDeleted} />
  }
  if (view !== 'chat') {
    return (
      <ProfileScreen
        mode={view === 'onboarding' ? 'onboarding' : 'edit'}
        onDone={() => setView('chat')}
        onAccountDeleted={handleAccountDeleted}
      />
    )
  }
  return <ChatScreen onLogout={handleLogout} onOpenProfile={() => setView('profile')} />
}

export default App
