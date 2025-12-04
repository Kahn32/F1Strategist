import { useEffect, useState } from 'react'
import './App.css'
import Landing from './Landing'

const API_BASE = 'http://localhost:5003/api'

function App() {
  // Auth state
  const [isAuthenticated, setIsAuthenticated] = useState(false)
  const [authToken, setAuthToken] = useState(localStorage.getItem('f1_token'))
  const [teamData, setTeamData] = useState(JSON.parse(localStorage.getItem('f1_team') || 'null'))

  // Page state
  const [page, setPage] = useState('dashboard')
  const [data, setData] = useState(null)
  const [driver, setDriver] = useState('')
  const [team, setTeam] = useState('')
  const [auto, setAuto] = useState(false)
  const [loading, setLoading] = useState(false)
  const [tracks, setTracks] = useState([])
  const [selectedTrack, setSelectedTrack] = useState('')

  // Manual input state
  const [manualData, setManualData] = useState({
    driver: 'VER',
    tire_temps: [95, 95, 95, 95],
    tire_pressure: [21, 21, 21, 21],
    lap_time: 90,
    lap_number: 1
  })

  // Telemetry config state (restored from original)
  const [telemetryTab, setTelemetryTab] = useState('manual')  // 'manual' or 'feed'
  const [feedUrl, setFeedUrl] = useState(localStorage.getItem('feedUrl') || '')
  const [feedType, setFeedType] = useState(localStorage.getItem('feedType') || 'ws')
  const [simulating, setSimulating] = useState(false)
  const [fieldMap, setFieldMap] = useState(() => {
    const stored = localStorage.getItem('fieldMap')
    return stored ? JSON.parse(stored) : {
      driver_id: 'Driver',
      lap_time: 'LapTime',
      sector_times: 'Sectors',
      tyre_temp: 'TyreTemp',
      tyre_pressure: 'TyrePres',
      pit_flag: 'PitIn',
      timestamp: 'Time'
    }
  })

  // Weather state
  const [weather, setWeather] = useState({
    temperature: 25,
    rain_probability: 0,
    track_condition: 'dry'
  })

  const handleSaveFeed = () => {
    localStorage.setItem('feedUrl', feedUrl)
    localStorage.setItem('feedType', feedType)
    localStorage.setItem('fieldMap', JSON.stringify(fieldMap))
    alert('Configuration saved!')
  }

  const handleMapChange = (key, value) => {
    setFieldMap({ ...fieldMap, [key]: value })
  }


  // Check auth on mount
  useEffect(() => {
    if (authToken && teamData) {
      setIsAuthenticated(true)
    }
  }, [])

  // Fetch tracks on auth
  useEffect(() => {
    if (isAuthenticated) {
      fetch(`${API_BASE}/tracks`)
        .then(res => res.json())
        .then(data => {
          setTracks(data.tracks || [])
          // Default to Qatar (QAT) for demo purposes if available, else first track
          const defaultTrack = data.tracks.find(t => t.id === 'QAT') || data.tracks[0]
          if (defaultTrack) setSelectedTrack(defaultTrack.id)
        })
        .catch(err => console.error("Failed to load tracks", err))
    }
  }, [isAuthenticated])

  // Fetch decision with auth
  const fetchDecision = async ({ advance = false, driver, team } = {}) => {
    if (!authToken) return null

    try {
      const params = new URLSearchParams()
      if (advance) params.set('advance', '1')
      if (driver) params.set('driver', driver)
      if (team) params.set('team', team)
      if (selectedTrack) params.set('track_id', selectedTrack)

      const url = `${API_BASE}/decision?${params.toString()}`
      const res = await fetch(url, {
        headers: { 'Authorization': `Bearer ${authToken}` }
      })

      if (!res.ok) {
        if (res.status === 401) {
          handleLogout()
          return null
        }
        throw new Error('API error')
      }

      const prediction = await res.json()
      return applyWeatherStrategy(prediction)  // Apply weather override!
    } catch (err) {
      console.error('Fetch error:', err)
      return null
    }
  }

  // Weather strategy override function
  const fetchPrediction = async () => {
    if (!driver) return null
    try {
      const res = await fetch(`${API_BASE}/predict?driver=${driver}`, {
        headers: {
          'Authorization': `Bearer ${authToken}`
        }
      })

      if (!res.ok) {
        if (res.status === 401) {
          handleLogout()
          return null
        }
        throw new Error('API error')
      }

      const prediction = await res.json()
      return applyWeatherStrategy(prediction)  // Apply weather override
    } catch (err) {
      console.error('Fetch error:', err)
      return null
    }
  }

  // Weather Strategy Override Layer - ENHANCED & REALISTIC
  const applyWeatherStrategy = (prediction) => {
    if (!prediction) return prediction

    const dec = { ...prediction.decision }
    let override = false

    // === AGGRESSIVE WEATHER RESPONSE ===

    // EXTREME WET CONDITIONS → Urgent pit recommendation
    if (weather.track_condition === 'extreme') {
      if (!dec.call?.includes('FULL WET')) {
        if (dec.call?.includes('STAY OUT')) {
          dec.call = 'PIT NEXT LAP for FULL WET'
          dec.window = 'URGENT'
        } else {
          dec.call = 'PIT for FULL WET'
        }
        override = true
      }
    }

    // WET TRACK → Strong recommendation for Full Wets
    else if (weather.track_condition === 'wet') {
      if (!dec.call?.includes('FULL WET')) {
        if (dec.call?.includes('STAY OUT')) {
          dec.call = 'PIT NEXT LAP for FULL WET'
          dec.window = 'This lap or next'
        } else {
          dec.call = 'PIT for FULL WET'
        }
        override = true
      }
    }

    // HEAVY RAIN COMING (>80%) → Recommend early pit for Intermediates
    else if (weather.rain_probability > 80) {
      if (!dec.call?.includes('INTERMEDIATE') && !dec.call?.includes('WET')) {
        if (dec.call?.includes('STAY OUT')) {
          dec.call = 'PIT SOON for INTERMEDIATE'
          dec.window = '1-3 laps'
        } else {
          dec.call = dec.call.replace('SOFT', 'INTERMEDIATE')
            .replace('MEDIUM', 'INTERMEDIATE')
            .replace('HARD', 'INTERMEDIATE')
        }
        override = true
      }
    }

    // DAMP TRACK → Suggest Intermediates
    else if (weather.track_condition === 'damp') {
      if (dec.call?.includes('SOFT') || dec.call?.includes('MEDIUM') || dec.call?.includes('HARD')) {
        dec.call = dec.call.replace('SOFT', 'INTERMEDIATE')
          .replace('MEDIUM', 'INTERMEDIATE')
          .replace('HARD', 'INTERMEDIATE')
        override = true
      } else if (dec.call?.includes('STAY OUT')) {
        // Don't force pit on damp, just recommend if already pitting
        dec.recommended_tire = 'INTERMEDIATE'
      }
    }

    // MODERATE RAIN (60-80%) → Change tire recommendation but don't force pit
    else if (weather.rain_probability > 60) {
      if (dec.call?.includes('SOFT') || dec.call?.includes('MEDIUM') || dec.call?.includes('HARD')) {
        dec.call = dec.call.replace('SOFT', 'INTERMEDIATE')
          .replace('MEDIUM', 'INTERMEDIATE')
          .replace('HARD', 'INTERMEDIATE')
        override = true
      } else if (dec.call?.includes('STAY OUT')) {
        dec.recommended_tire = 'INTERMEDIATE (rain expected)'
      }
    }

    // === ALWAYS SHOW TIRE SUGGESTION ===
    if (!dec.recommended_tire) {
      if (weather.track_condition === 'extreme') {
        dec.recommended_tire = 'FULL WET'
      } else if (weather.track_condition === 'wet') {
        dec.recommended_tire = 'FULL WET'
      } else if (weather.track_condition === 'damp' || weather.rain_probability > 60) {
        dec.recommended_tire = 'INTERMEDIATE'
      } else if (weather.rain_probability > 30) {
        dec.recommended_tire = 'SOFT (monitor rain)'
      } else {
        dec.recommended_tire = 'SOFT'
      }
    }

    if (override) {
      dec.weather_override = true
    }

    return { ...prediction, decision: dec }
  }

  // Auto-refresh loop
  useEffect(() => {
    if (!isAuthenticated) return

    let timer
    const load = () => {
      fetchDecision({ advance: auto, driver, team })
        .then(d => d && setData(d))
    }
    load()
    if (auto) {
      timer = setInterval(load, 2000)
    }
    return () => timer && clearInterval(timer)
    return () => timer && clearInterval(timer)
  }, [auto, driver, team, selectedTrack, isAuthenticated])

  // Login handler
  const handleLogin = async (e) => {
    e.preventDefault()
    const username = e.target.username.value
    const password = e.target.password.value

    try {
      const res = await fetch(`${API_BASE}/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password })
      })

      if (!res.ok) {
        alert('Invalid credentials')
        return
      }

      const data = await res.json()
      setAuthToken(data.token)
      setTeamData({ team: data.team, team_name: data.team_name, drivers: data.drivers })
      localStorage.setItem('f1_token', data.token)
      localStorage.setItem('f1_team', JSON.stringify({ team: data.team, team_name: data.team_name, drivers: data.drivers }))
      setIsAuthenticated(true)
    } catch (err) {
      alert('Login failed')
    }
  }

  // Logout handler
  const handleLogout = () => {
    setAuthToken(null)
    setTeamData(null)
    localStorage.removeItem('f1_token')
    localStorage.removeItem('f1_team')
    setIsAuthenticated(false)
  }

  // Manual telemetry submit
  const submitManualTelemetry = async () => {
    try {
      const res = await fetch(`${API_BASE}/manual_telemetry`, {
        method: 'POST',
        headers: {
          'Authorization': `Bearer ${authToken}`,
          'Content-Type': 'application/json'
        },
        body: JSON.stringify(manualData)
      })

      if (!res.ok) throw new Error('Submit failed')

      const result = await res.json()
      setData(result.prediction)
      alert('Prediction generated from manual input!')
    } catch (err) {
      alert('Error: ' + err.message)
    }
  }

  // Export race data
  const exportRaceData = async (format = 'csv') => {
    try {
      const res = await fetch(`${API_BASE}/export_race?format=${format}`, {
        headers: { 'Authorization': `Bearer ${authToken}` }
      })

      if (!res.ok) throw new Error('Export failed')

      if (format === 'csv') {
        const blob = await res.blob()
        const url = window.URL.createObjectURL(blob)
        const a = document.createElement('a')
        a.href = url
        a.download = 'race_data.csv'
        a.click()
      } else {
        const data = await res.json()
        console.log(data)
        alert('Check console for JSON data')
      }
    } catch (err) {
      alert('Error exporting: ' + err.message)
    }
  }

  const nextLap = () => {
    setLoading(true)
    fetchDecision({ advance: true, driver, team })
      .then(d => d && setData(d))
      .finally(() => setLoading(false))
  }

  // Show Landing Page if not authenticated
  if (!isAuthenticated) {
    return (<Landing onLoginSuccess={() => setIsAuthenticated(true)} />)
  }

  // Main App
  if (!data) return <div className="loading">Loading AI models...</div>

  const { decision, context, forecasts, explain, meta } = data
  const maxImportance = Math.max(...explain.map(e => Math.abs(e.importance)))

  return (
    <div className="app">
      {/* Top Navbar */}
      <nav className="top-navbar">
        <div className="navbar-left">
          <div className="brand">
            <div className="logo">F1</div>
            <span>TDP-SA</span>
          </div>
        </div>

        <div className="navbar-center">
          <button
            className={`nav-item ${page === 'dashboard' ? 'active' : ''}`}
            onClick={() => setPage('dashboard')}
          >
            📊 Dashboard
          </button>
          <button
            className={`nav-item ${page === 'setup' ? 'active' : ''}`}
            onClick={() => setPage('setup')}
          >
            🔧 Telemetry
          </button>
          <button
            className={`nav-item ${page === 'export' ? 'active' : ''}`}
            onClick={() => setPage('export')}
          >
            📥 Export & Analysis
          </button>
        </div>

        <div className="navbar-right">
          <div className="team-info">
            <div className="team-name">{teamData?.team_name}</div>
            <div className="team-code">{teamData?.team}</div>
          </div>
          <button className="btn-logout" onClick={handleLogout}>
            Logout
          </button>
        </div>
      </nav>

      {/* Main Content (Full Width) */}
      <main className="main-content-full">
        {/* DASHBOARD PAGE */}
        {page === 'dashboard' && (
          <div className="dashboard">
            <header className="dashboard-header">
              <div className="race-info">
                <h1>STRATEGY ADVISOR</h1>
                <div className="meta-pill">
                  <span className="team-tag">{meta.team || '---'}</span>
                  <span className="driver-tag">{meta.driver || '---'}</span>
                  <span className="lap-tag">L{meta.lap_index + 1}/{meta.total}</span>
                </div>
              </div>

              <div className="controls">
                <select
                  value={selectedTrack}
                  onChange={(e) => setSelectedTrack(e.target.value)}
                  className="track-select"
                  style={{ maxWidth: '200px' }}
                >
                  {tracks.map(t => (
                    <option key={t.id} value={t.id}>{t.name} ({t.country})</option>
                  ))}
                </select>
                <select value={driver} onChange={(e) => setDriver(e.target.value)}>
                  <option value="">Select Driver</option>
                  {teamData?.drivers.map(d => (
                    <option key={d} value={d}>{d}</option>
                  ))}
                </select>
                <button
                  className={`btn-toggle ${auto ? 'active' : ''}`}
                  onClick={() => setAuto(!auto)}
                >
                  {auto ? 'AUTO' : 'MANUAL'}
                </button>
                <button className="btn-next" onClick={nextLap} disabled={loading || auto}>
                  NEXT LAP
                </button>
              </div>
            </header>

            <div className="decision-banner">
              <div className={`call-box ${decision.call?.includes('PIT') ? 'pit-now' : 'stay-out'}`}>
                <div className="call-label">RECOMMENDATION</div>
                <div className="call-value">{decision.call}</div>
              </div>
              <div className="decision-metrics">
                <div className="metric">
                  <span className="label">CONFIDENCE</span>
                  <span className="value">{decision.confidence}%</span>
                </div>
                <div className="metric">
                  <span className="label">WINDOW</span>
                  <span className="value">{decision.window}</span>
                </div>
                <div className="metric danger">
                  <span className="label">COST OF ERROR</span>
                  <span className="value">{decision.cost_of_error_seconds}s</span>
                </div>
                {decision.recommended_tire && (
                  <div className="metric">
                    <span className="label">🏁 RECOMMENDED TIRE</span>
                    <span className="value" style={{ color: '#00d4ff' }}>{decision.recommended_tire}</span>
                  </div>
                )}
              </div>

              {/* Track Context Warnings */}
              {context.track_warnings && context.track_warnings.length > 0 && (
                <div className="track-warnings-banner" style={{
                  marginTop: '10px',
                  padding: '10px',
                  background: 'rgba(255, 165, 0, 0.15)',
                  border: '1px solid orange',
                  borderRadius: '8px',
                  color: 'orange',
                  display: 'flex',
                  gap: '10px',
                  alignItems: 'center'
                }}>
                  <span style={{ fontSize: '1.2em' }}>⚠️</span>
                  <div style={{ display: 'flex', gap: '15px' }}>
                    {context.track_warnings.map((w, i) => (
                      <span key={i} style={{ fontWeight: 'bold' }}>{w}</span>
                    ))}
                  </div>
                </div>
              )}
            </div>

            <div className="grid-layout">
              <div className="card pace-card">
                <h3>Pace & Degradation</h3>
                <div className="stat-row">
                  <span>Forecast Pace</span>
                  <span className="mono">{forecasts.lap_time_pred}s</span>
                </div>
                <div className="stat-row">
                  <span>Degradation</span>
                  <span className="mono">{forecasts.degradation}</span>
                </div>
                <div className="stat-row">
                  <span>Rival Delta</span>
                  <span className={`mono ${forecasts.rival_delta > 0 ? 'pos' : 'neg'}`}>
                    {forecasts.rival_delta > 0 ? '+' : ''}{forecasts.rival_delta}s
                  </span>
                </div>
              </div>

              <div className="card health-card">
                <h3>Tire Health</h3>
                <div className="tire-grid">
                  {['FL', 'FR', 'RL', 'RR'].map((pos, i) => (
                    <div key={pos} className="tire-cell">
                      <div className="pos-label">{pos}</div>
                      <div className="tire-data">
                        <div>{(context.temp_forecast + i * 0.2).toFixed(1)}°C</div>
                        <div>{(context.pressure_forecast + i * 0.05).toFixed(2)}psi</div>
                      </div>
                    </div>
                  ))}
                </div>
                {context.anomaly_flag && <div className="anomaly-alert">⚠️ ANOMALY DETECTED</div>}
              </div>

              <div className="card life-card">
                <h3>Tire Life</h3>
                <div className="life-gauge">
                  <svg viewBox="0 0 100 50">
                    <path d="M10,50 A40,40 0 0,1 90,50" fill="none" stroke="#333" strokeWidth="10" />
                    <path
                      d="M10,50 A40,40 0 0,1 90,50"
                      fill="none"
                      stroke={context.tire_life_pct < 30 ? "#ff3333" : "#00ff00"}
                      strokeWidth="10"
                      strokeDasharray="126"
                      strokeDashoffset={126 - (126 * context.tire_life_pct / 100)}
                    />
                  </svg>
                  <div className="life-value">{context.tire_life_pct}%</div>
                </div>
              </div>

              {/* 3D Tire Visualizer with Heatmap */}
              <div className="card tire-visualizer-card">
                <h3>🔥 3D Tire Temperature</h3>
                <div className="tire-3d-grid">
                  {['FL', 'FR', 'RL', 'RR'].map((pos, i) => {
                    const temp = context.temp_forecast + i * 0.2
                    const pressure = context.pressure_forecast + i * 0.05

                    // Temperature to color mapping (70-120°C range)
                    const getTempColor = (t) => {
                      const normalized = Math.max(0, Math.min(1, (t - 70) / 50))
                      if (normalized < 0.33) {
                        // Cold: Blue -> Cyan
                        const ratio = normalized / 0.33
                        return `rgb(${Math.floor(ratio * 100)}, ${Math.floor(200 + ratio * 55)}, 255)`
                      } else if (normalized < 0.66) {
                        // Warm: Cyan -> Yellow
                        const ratio = (normalized - 0.33) / 0.33
                        return `rgb(${Math.floor(100 + ratio * 155)}, ${Math.floor(255 - ratio * 55)}, ${Math.floor(255 * (1 - ratio))})`
                      } else {
                        // Hot: Yellow -> Red
                        const ratio = (normalized - 0.66) / 0.34
                        return `rgb(255, ${Math.floor(200 * (1 - ratio))}, 0)`
                      }
                    }

                    const fillColor = getTempColor(temp)

                    return (
                      <div key={pos} className="tire-3d">
                        <div className="tire-label">{pos}</div>
                        <svg viewBox="0 0 100 140" className="tire-svg">
                          {/* 3D Tire Shape with Gradient */}
                          <defs>
                            <radialGradient id={`tire-grad-${pos}`}>
                              <stop offset="0%" stopColor={fillColor} />
                              <stop offset="70%" stopColor={fillColor} stopOpacity="0.8" />
                              <stop offset="100%" stopColor="#000" stopOpacity="0.9" />
                            </radialGradient>
                            <linearGradient id={`side-grad-${pos}`} x1="0%" y1="0%" x2="0%" y2="100%">
                              <stop offset="0%" stopColor={fillColor} stopOpacity="0.6" />
                              <stop offset="100%" stopColor="#000" stopOpacity="0.8" />
                            </linearGradient>
                          </defs>

                          {/* Tire Side (3D effect) */}
                          <ellipse cx="50" cy="45" rx="30" ry="15" fill={`url(#side-grad-${pos})`} />

                          {/* Tire Front Face */}
                          <ellipse cx="50" cy="70" rx="30" ry="30" fill={`url(#tire-grad-${pos})`} stroke="#111" strokeWidth="2" />

                          {/* Tire Inner Circle */}
                          <circle cx="50" cy="70" r="15" fill="#222" stroke="#444" strokeWidth="1" />

                          {/* Tread Lines */}
                          <path d="M 30,70 Q 35,65 40,70 T 50,70 T 60,70 T 70,70"
                            stroke="#000" strokeWidth="1.5" fill="none" opacity="0.5" />
                          <path d="M 30,75 Q 35,70 40,75 T 50,75 T 60,75 T 70,75"
                            stroke="#000" strokeWidth="1.5" fill="none" opacity="0.5" />
                        </svg>
                        <div className="tire-temp-display">
                          <span className="temp-value">{temp.toFixed(1)}°C</span>
                          <span className="press-value">{pressure.toFixed(2)} psi</span>
                        </div>
                      </div>
                    )
                  })}
                </div>
                <div className="temp-legend">
                  <div className="legend-bar">
                    <div className="legend-gradient"></div>
                  </div>
                  <div className="legend-labels">
                    <span>70°C Cold</span>
                    <span>95°C Optimal</span>
                    <span>120°C Hot</span>
                  </div>
                </div>
              </div>

              {/* Weather Card */}
              <div className="card weather-card">
                <h3>🌦️ Weather</h3>
                <div className="weather-display">
                  <div className="weather-icon">
                    {weather.rain_probability > 60 ? '🌧️' : weather.rain_probability > 30 ? '⛅' : '☀️'}
                  </div>
                  <div className="weather-stats">
                    <div className="weather-stat">
                      <span className="label">Temperature</span>
                      <span className="value">{weather.temperature}°C</span>
                    </div>
                    <div className="weather-stat">
                      <span className="label">Rain</span>
                      <span className="value">{weather.rain_probability}%</span>
                    </div>
                    <div className="weather-stat">
                      <span className="label">Track</span>
                      <span className="value">{weather.track_condition.toUpperCase()}</span>
                    </div>
                  </div>
                </div>
                <div className="weather-controls">
                  <div className="control-row">
                    <label>Temp (°C)</label>
                    <input
                      type="range"
                      min="0"
                      max="50"
                      value={weather.temperature}
                      onChange={(e) => setWeather({ ...weather, temperature: parseInt(e.target.value) })}
                    />
                    <span>{weather.temperature}°C</span>
                  </div>
                  <div className="control-row">
                    <label>Rain (%)</label>
                    <input
                      type="range"
                      min="0"
                      max="100"
                      value={weather.rain_probability}
                      onChange={(e) => setWeather({ ...weather, rain_probability: parseInt(e.target.value) })}
                    />
                    <span>{weather.rain_probability}%</span>
                  </div>
                  <div className="control-row">
                    <label>Track</label>
                    <select
                      value={weather.track_condition}
                      onChange={(e) => setWeather({ ...weather, track_condition: e.target.value })}
                    >
                      <option value="dry">Dry</option>
                      <option value="damp">Damp</option>
                      <option value="wet">Wet</option>
                      <option value="extreme">Extreme</option>
                    </select>
                  </div>
                </div>
                {(weather.rain_probability > 60 || weather.track_condition !== 'dry') && (
                  <div className="strategy-override-badge">
                    ⚠️ STRATEGY OVERRIDE ACTIVE
                  </div>
                )}
              </div>

              <div className="card explain-card">
                <h3>Decision Factors</h3>
                <div className="factors-list">
                  {explain.map((item) => (
                    <div key={item.feature} className="factor-row">
                      <span className="factor-name">{item.feature}</span>
                      <div className="factor-bar-bg">
                        <div
                          className="factor-bar-fill"
                          style={{ width: `${Math.min((Math.abs(item.importance) / maxImportance) * 100, 100)}%` }}
                        />
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        )
        }

        {/* TELEMETRY PAGE */}
        {
          page === 'setup' && (
            <div className="setup-page">
              <header className="page-header">
                <h1>Telemetry Configuration</h1>
                <p>Configure data feeds or input manual telemetry</p>
              </header>

              <div className="tabs">
                <button
                  className={`tab ${telemetryTab === 'manual' ? 'active' : ''}`}
                  onClick={() => setTelemetryTab('manual')}
                >
                  Manual Input
                </button>
                <button
                  className={`tab ${telemetryTab === 'feed' ? 'active' : ''}`}
                  onClick={() => setTelemetryTab('feed')}
                >
                  Feed Configuration
                </button>
              </div>

              {/* MANUAL INPUT TAB */}
              {telemetryTab === 'manual' && (
                <div className="setup-grid">
                  <div className="card setup-card">
                    <h2>Manual Telemetry Input</h2>
                    <p className="help-text">Enter tire data manually to get instant predictions</p>

                    <div className="form-group">
                      <label>Driver</label>
                      <select
                        value={manualData.driver}
                        onChange={e => setManualData({ ...manualData, driver: e.target.value })}
                      >
                        {teamData?.drivers.map(d => (
                          <option key={d} value={d}>{d}</option>
                        ))}
                      </select>
                    </div>

                    <div className="form-group">
                      <label>Lap Number</label>
                      <input
                        type="number"
                        value={manualData.lap_number}
                        onChange={e => setManualData({ ...manualData, lap_number: parseInt(e.target.value) })}
                      />
                    </div>

                    <div className="form-group">
                      <label>Tire Temperatures (°C)</label>
                      <div className="tire-grid-input">
                        {['FL', 'FR', 'RL', 'RR'].map((pos, i) => (
                          <div key={pos}>
                            <label>{pos}</label>
                            <input
                              type="number"
                              value={manualData.tire_temps[i]}
                              onChange={e => {
                                const newTemps = [...manualData.tire_temps]
                                newTemps[i] = parseFloat(e.target.value)
                                setManualData({ ...manualData, tire_temps: newTemps })
                              }}
                            />
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="form-group">
                      <label>Tire Pressures (PSI)</label>
                      <div className="tire-grid-input">
                        {['FL', 'FR', 'RL', 'RR'].map((pos, i) => (
                          <div key={pos}>
                            <label>{pos}</label>
                            <input
                              type="number"
                              step="0.1"
                              value={manualData.tire_pressure[i]}
                              onChange={e => {
                                const newPress = [...manualData.tire_pressure]
                                newPress[i] = parseFloat(e.target.value)
                                setManualData({ ...manualData, tire_pressure: newPress })
                              }}
                            />
                          </div>
                        ))}
                      </div>
                    </div>

                    <div className="form-group">
                      <label>Lap Time (seconds)</label>
                      <input
                        type="number"
                        step="0.001"
                        value={manualData.lap_time}
                        onChange={e => setManualData({ ...manualData, lap_time: parseFloat(e.target.value) })}
                      />
                    </div>

                    <button className="btn primary" onClick={submitManualTelemetry}>
                      Get AI Prediction
                    </button>
                  </div>
                </div>
              )}

              {/* FEED CONFIGURATION TAB (Original telemetry page) */}
              {telemetryTab === 'feed' && (
                <div className="setup-grid">
                  <div className="card setup-card">
                    <h2>Feed Connection</h2>
                    <div className="form-group">
                      <label>Protocol</label>
                      <select value={feedType} onChange={(e) => setFeedType(e.target.value)}>
                        <option value="ws">WebSocket</option>
                        <option value="http">HTTP Polling</option>
                        <option value="udp">UDP Socket</option>
                      </select>
                    </div>
                    <div className="form-group">
                      <label>Endpoint URL</label>
                      <input
                        value={feedUrl}
                        onChange={(e) => setFeedUrl(e.target.value)}
                        placeholder="wss://api.team.com/telemetry"
                      />
                    </div>
                    <div className="actions">
                      <button className="btn primary" onClick={handleSaveFeed}>Save Configuration</button>
                      <button
                        className={`btn ${simulating ? 'danger' : 'secondary'}`}
                        onClick={() => setSimulating(!simulating)}
                      >
                        {simulating ? 'Stop Simulation' : 'Start Simulation Feed'}
                      </button>
                    </div>
                    {simulating && <div className="sim-badge">SENDING DUMMY DATA...</div>}
                  </div>

                  <div className="card setup-card">
                    <h2>Schema Mapping</h2>
                    <div className="mapping-list">
                      {Object.keys(fieldMap).map((k) => (
                        <div key={k} className="map-row">
                          <span className="key">{k}</span>
                          <span className="arrow">→</span>
                          <input
                            value={fieldMap[k]}
                            onChange={(e) => handleMapChange(k, e.target.value)}
                          />
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )
        }

        {/* EXPORT & ANALYSIS PAGE */}
        {
          page === 'export' && (
            <div className="export-page">
              <header className="page-header">
                <h1>Data Export & Post-Race Analysis</h1>
                <p>Download race data and analyze AI accuracy</p>
              </header>

              <div className="export-grid">
                <div className="card export-card">
                  <h2>📥 Export Race Data</h2>
                  <p>Download all predictions and telemetry from this session</p>

                  <div className="export-buttons">
                    <button className="btn primary" onClick={() => exportRaceData('csv')}>
                      Download CSV
                    </button>
                    <button className="btn secondary" onClick={() => exportRaceData('json')}>
                      Download JSON
                    </button>
                  </div>

                  <div className="export-info">
                    <p><strong>Includes:</strong></p>
                    <ul>
                      <li>All lap-by-lap predictions</li>
                      <li>Tire life percentages</li>
                      <li>Recommendations (PIT/STAY OUT)</li>
                      <li>Confidence scores</li>
                      <li>Actual decisions (if recorded)</li>
                    </ul>
                  </div>
                </div>

                <div className="card analysis-card">
                  <h2>📊 Post-Race Analysis</h2>
                  <p>Upload actual pit stop decisions to calculate AI accuracy</p>

                  <div className="analysis-form">
                    <div className="form-group">
                      <label>Enter Actual Pit Decisions</label>
                      <textarea
                        placeholder={`Format (lap:decision):\n12:STAY OUT\n23:PIT NOW\n45:STAY OUT`}
                        rows="6"
                        id="decisionsInput"
                        style={{
                          width: '100%',
                          padding: '1rem',
                          background: '#222',
                          border: '1px solid #444',
                          color: 'white',
                          borderRadius: '4px',
                          fontFamily: 'monospace',
                          fontSize: '0.9rem'
                        }}
                      />
                    </div>

                    <button
                      className="btn primary"
                      onClick={async () => {
                        const input = document.getElementById('decisionsInput').value
                        const lines = input.split('\n').filter(l => l.trim())
                        const actual_decisions = lines.map(line => {
                          const [lap, decision] = line.split(':').map(s => s.trim())
                          return { lap: parseInt(lap), decision }
                        })

                        if (actual_decisions.length === 0) {
                          alert('Please enter at least one decision')
                          return
                        }

                        try {
                          const res = await fetch(`${API_BASE}/post_race_analysis`, {
                            method: 'POST',
                            headers: {
                              'Authorization': `Bearer ${authToken}`,
                              'Content-Type': 'application/json'
                            },
                            body: JSON.stringify({ actual_decisions })
                          })

                          if (!res.ok) throw new Error('Analysis failed')

                          const result = await res.json()
                          document.getElementById('analysisResult').innerHTML = `
                          <div style="padding: 1.5rem; background: rgba(0,255,0,0.1); border: 1px solid #0f0; border-radius: 8px; margin-top: 1rem;">
                            <h3 style="margin: 0 0 1rem 0; color: #0f0;">✅ Analysis Complete</h3>
                            <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 1rem;">
                              <div>
                                <div style="font-size: 2rem; font-weight: bold; color: white;">${result.accuracy}%</div>
                                <div style="color: #aaa;">Accuracy</div>
                              </div>
                              <div>
                                <div style="font-size: 2rem; font-weight: bold; color: white;">${result.correct_predictions}/${result.total_decisions}</div>
                                <div style="color: #aaa;">Correct Calls</div>
                              </div>
                            </div>
                          </div>
                        `
                        } catch (err) {
                          alert('Error: ' + err.message)
                        }
                      }}
                    >
                      Calculate Accuracy
                    </button>

                    <div id="analysisResult"></div>
                  </div>
                </div>
              </div>
            </div>
          )
        }
      </main >
    </div >
  )
}

export default App
