import { useState } from 'react'
import './Landing.css'

function Landing({ onLoginSuccess }) {
    const [showLogin, setShowLogin] = useState(false)
    const [showSignup, setShowSignup] = useState(false)
    const [signupData, setSignupData] = useState({
        teamName: '',
        username: '',
        password: '',
        confirmPassword: ''
    })

    const handleLogin = async (e) => {
        e.preventDefault()
        const username = e.target.username.value
        const password = e.target.password.value

        try {
            const res = await fetch('http://localhost:5002/api/login', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ username, password })
            })

            if (!res.ok) {
                alert('Invalid credentials')
                return
            }

            const data = await res.json()
            localStorage.setItem('f1_token', data.token)
            localStorage.setItem('f1_team', JSON.stringify({
                team: data.team,
                team_name: data.team_name,
                drivers: data.drivers
            }))

            onLoginSuccess()
        } catch (err) {
            alert('Login failed')
        }
    }

    const handleSignup = async (e) => {
        e.preventDefault()

        if (signupData.password !== signupData.confirmPassword) {
            alert('Passwords do not match!')
            return
        }

        alert(`Signup feature coming soon! For now, use demo account:\nUsername: demo\nPassword: demo`)
    }

    if (showLogin) {
        return (
            <div className="landing">
                <div className="login-modal">
                    <button className="close-btn" onClick={() => setShowLogin(false)}>×</button>
                    <h2>Team Login</h2>
                    <form onSubmit={handleLogin}>
                        <input name="username" placeholder="Username" required />
                        <input name="password" type="password" placeholder="Password" required />
                        <button type="submit" className="btn-primary">Login</button>
                    </form>
                    <p className="switch-auth">
                        Don't have an account? <span onClick={() => { setShowLogin(false); setShowSignup(true) }}>Sign up</span>
                    </p>
                </div>
            </div>
        )
    }

    if (showSignup) {
        return (
            <div className="landing">
                <div className="login-modal signup-modal">
                    <button className="close-btn" onClick={() => setShowSignup(false)}>×</button>
                    <h2>Create F1 Team Account</h2>
                    <form onSubmit={handleSignup}>
                        <input
                            placeholder="Team Name (e.g., Ferrari Racing)"
                            value={signupData.teamName}
                            onChange={e => setSignupData({ ...signupData, teamName: e.target.value })}
                            required
                        />
                        <input
                            placeholder="Username"
                            value={signupData.username}
                            onChange={e => setSignupData({ ...signupData, username: e.target.value })}
                            required
                        />
                        <input
                            type="password"
                            placeholder="Password"
                            value={signupData.password}
                            onChange={e => setSignupData({ ...signupData, password: e.target.value })}
                            required
                        />
                        <input
                            type="password"
                            placeholder="Confirm Password"
                            value={signupData.confirmPassword}
                            onChange={e => setSignupData({ ...signupData, confirmPassword: e.target.value })}
                            required
                        />
                        <button type="submit" className="btn-primary">Create Account</button>
                    </form>
                    <p className="switch-auth">
                        Already have an account? <span onClick={() => { setShowSignup(false); setShowLogin(true) }}>Login</span>
                    </p>
                </div>
            </div>
        )
    }

    return (
        <div className="landing">
            {/* Hero Section with Sparks Background */}
            <section className="hero" style={{ backgroundImage: `url(/f1_assets/img9.jpg)` }}>
                <div className="hero-overlay"></div>
                <div className="hero-content">
                    <div className="logo-animated">
                        <div className="f1-logo">F1</div>
                        <div className="logo-text">TDP-SA</div>
                    </div>

                    <h1 className="hero-title">
                        <span className="title-line">TIRE DECISION PREDICTION</span>
                        <span className="title-line accent">STRATEGY ADVISOR</span>
                    </h1>

                    <p className="hero-subtitle">
                        AI-powered tire strategy recommendations for Formula 1 teams.
                        <br />
                        Real-time predictions. Driver-specific models. Race-winning decisions.
                    </p>

                    <div className="cta-buttons">
                        <button className="btn-hero primary" onClick={() => setShowLogin(true)}>
                            <span>TEAM LOGIN</span>
                            <div className="btn-glow"></div>
                        </button>
                        <button className="btn-hero secondary" onClick={() => setShowSignup(true)}>
                            <span>CREATE ACCOUNT</span>
                        </button>
                    </div>

                    <div className="stats-bar">
                        <div className="stat">
                            <div className="stat-value">23</div>
                            <div className="stat-label">Driver Models</div>
                        </div>
                        <div className="stat">
                            <div className="stat-value">207</div>
                            <div className="stat-label">AI Models</div>
                        </div>
                        <div className="stat">
                            <div className="stat-value">20K+</div>
                            <div className="stat-label">Training Laps</div>
                        </div>
                    </div>
                    <div
                        className="scroll-indicator"
                        onClick={() => window.scrollTo({ top: window.innerHeight, behavior: 'smooth' })}
                        style={{ cursor: 'pointer' }}
                    >
                        <div className="scroll-arrow"></div>
                    </div>
                </div>
            </section>

            {/* The Grid - Team Driver Pairs */}
            <section className="drivers-showcase">
                <h2 className="section-title">THE 2025 GRID</h2>
                <p className="section-subtitle">Powered by Driver-Specific AI Models</p>

                <div className="drivers-grid">
                    <div className="driver-card" style={{ backgroundImage: `url(/f1_assets/img11.jpg)` }}>
                        <div className="card-overlay"></div>
                        <div className="driver-info">
                            <h3>RED BULL RACING</h3>
                            <p>Verstappen / Tsunoda</p>
                        </div>
                    </div>

                    <div className="driver-card" style={{ backgroundImage: `url(/f1_assets/img12.jpg)` }}>
                        <div className="card-overlay"></div>
                        <div className="driver-info">
                            <h3>SCUDERIA FERRARI</h3>
                            <p>Hamilton / Leclerc</p>
                        </div>
                    </div>

                    <div className="driver-card" style={{ backgroundImage: `url(/f1_assets/img1.jpg)` }}>
                        <div className="card-overlay"></div>
                        <div className="driver-info">
                            <h3>McLAREN F1</h3>
                            <p>Norris / Piastri</p>
                        </div>
                    </div>

                    <div className="driver-card" style={{ backgroundImage: `url(/f1_assets/img8.jpg)` }}>
                        <div className="card-overlay"></div>
                        <div className="driver-info">
                            <h3>ALPINE F1</h3>
                            <p>Gasly / Colapinto</p>
                        </div>
                    </div>

                    <div className="driver-card" style={{ backgroundImage: `url(/f1_assets/img6.jpg)` }}>
                        <div className="card-overlay"></div>
                        <div className="driver-info">
                            <h3>HAAS F1</h3>
                            <p>Bearman / Ocon</p>
                        </div>
                    </div>

                    <div className="driver-card" style={{ backgroundImage: `url(/f1_assets/img13.jpg)` }}>
                        <div className="card-overlay"></div>
                        <div className="driver-info">
                            <h3>LEGENDS</h3>
                            <p>Vettel / Alonso</p>
                        </div>
                    </div>
                </div>
            </section>

            {/* Feature Spotlight - Race Start */}
            <section className="feature-spotlight left" style={{ backgroundImage: `url(/f1_assets/img2.jpg)` }}>
                <div className="spotlight-overlay"></div>
                <div className="spotlight-content">
                    <h2>REAL-TIME STRATEGY</h2>
                    <p>Analyze the race start and predict tire degradation in real-time. Our AI processes telemetry at 10Hz to give you the edge in the opening laps.</p>
                    <ul className="feature-list">
                        <li>Live Telemetry Stream</li>
                        <li>Gap-to-Car Ahead Analysis</li>
                        <li>Undercut Prediction</li>
                    </ul>
                </div>
            </section>

            {/* Feature Spotlight - Cornering */}
            <section className="feature-spotlight right" style={{ backgroundImage: `url(/f1_assets/img10.jpg)` }}>
                <div className="spotlight-overlay"></div>
                <div className="spotlight-content">
                    <h2>CORNER-BY-CORNER ANALYSIS</h2>
                    <p>Understand tire wear on a granular level. Our TCN models analyze lateral G-forces and slip angles to predict thermal degradation.</p>
                    <ul className="feature-list">
                        <li>Thermal Degradation Models</li>
                        <li>Surface Temp Prediction</li>
                        <li>Graining Alerts</li>
                    </ul>
                </div>
            </section>

            {/* Tech Stack Section */}
            <section className="tech-stack">
                <h2 className="section-title">ENTERPRISE-GRADE TECHNOLOGY</h2>
                <div className="tech-grid">
                    <div className="tech-item">TCN</div>
                    <div className="tech-item">BiLSTM</div>
                    <div className="tech-item">GRU</div>
                    <div className="tech-item">Transformer</div>
                    <div className="tech-item">XGBoost</div>
                    <div className="tech-item">Transfer Learning</div>
                </div>
            </section>

            {/* CTA Section - Victory */}
            <section className="cta-section" style={{ backgroundImage: `url(/f1_assets/img3.jpg)` }}>
                <div className="cta-overlay"></div>
                <div className="cta-content">
                    <h2>READY TO WIN?</h2>
                    <p>Join the teams using AI to make race-winning decisions.</p>
                    <button className="btn-hero primary large" onClick={() => setShowLogin(true)}>
                        <span>GET STARTED NOW</span>
                    </button>
                </div>
            </section>

            {/* Footer */}
            <footer className="landing-footer">
                <p>© 2024 F1 TDP-SA • Tire Decision Prediction - Strategy Advisor</p>
                <p className="demo-creds">Demo Login: <code>demo / demo</code></p>
            </footer>
        </div>
    )
}

export default Landing
