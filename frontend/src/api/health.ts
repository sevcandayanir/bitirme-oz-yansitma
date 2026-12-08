export type HealthStatus = { status: string }

/** Backend'in ayakta olup olmadığını sorar. */
export async function fetchHealth(): Promise<HealthStatus> {
  const response = await fetch('/api/health')
  if (!response.ok) {
    throw new Error(`Backend yanıt vermedi (HTTP ${response.status})`)
  }
  return (await response.json()) as HealthStatus
}
