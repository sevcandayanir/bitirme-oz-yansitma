import { useState } from 'react'
import { tokenStore } from './api/client'
import { AuthScreen } from './components/AuthScreen'
import { ChatScreen } from './components/ChatScreen'

function App() {
  const [token, setToken] = useState(tokenStore.get())

  const handleAuthenticated = (newToken: string) => {
    tokenStore.set(newToken)
    setToken(newToken)
  }

  const handleLogout = () => {
    tokenStore.clear()
    setToken(null)
  }

  return token ? (
    <ChatScreen onLogout={handleLogout} />
  ) : (
    <AuthScreen onAuthenticated={handleAuthenticated} />
  )
}

export default App
