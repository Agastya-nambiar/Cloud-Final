with open('phase2/dashboard_v2.py', 'r') as f:
    content = f.read()

old_css = '''/* Ensure sidebar toggle button is ALWAYS visible and clickable */
[data-testid="collapsedControl"] {
    position: fixed !important;
    top: 80px !important;
    left: 0 !important;
    z-index: 999999 !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    background: var(--bg-secondary) !important;
    border: 2px solid var(--border) !important;
    border-radius: 0 8px 8px 0 !important;
    color: var(--text-primary) !important;
    width: 44px !important;
    height: 44px !important;
    cursor: pointer !important;
    box-shadow: 0 4px 12px rgba(0,0,0,0.3) !important;
}

[data-testid="collapsedControl"] svg {
    color: var(--text-primary) !important;
    fill: var(--text-primary) !important;
    width: 20px !important;
    height: 20px !important;
}

[data-testid="collapsedControl"]:hover {
    background: var(--bg-tertiary) !important;
    border-color: var(--accent) !important;
    transform: scale(1.05) !important;
}

[data-testid="stSidebar"][aria-expanded="false"] {
    margin-left: -20rem !important;
    transition: margin 0.3s ease !important;
}

[data-testid="stSidebar"][aria-expanded="true"] {
    margin-left: 0 !important;
    transition: margin 0.3s ease !important;
}

/* Override Streamlit's default collapsed state */
[data-testid="stSidebar"][aria-expanded="false"] .stMainButton {
    visibility: hidden !important;
}

.st-emotion-cache-190aj {
    margin-left: -20rem !important;
}

.stMainButton {
    position: fixed !important;
    top: 80px !important;
    left: 0 !important;
    z-index: 99999 !important;
    display: flex !important;
    align-items: center !important;
    justify-content: center !important;
    background: var(--bg-secondary) !important;
    border: 2px solid var(--border) !important;
    border-radius: 0 8px 8px 0 !important;
    color: var(--text-primary) !important;
    width: 44px !important;
    height: 44px !important;
    cursor: pointer !important;
    box-shadow: 0 4px 12px rgba(0,0,0,0.3) !important;
}

.stMainButton svg {
    color: var(--text-primary) !important;
    fill: var(--text-primary) !important;
    width: 20px !important;
    height: 20px !important;
}

.stMainButton:hover {
    background: var(--bg-tertiary) !important;
    border-color: var(--accent) !important;
    transform: scale(1.05) !important;
}'''

new_css = '''/* Keep sidebar toggle button visible in both states */
[data-testid="collapsedControl"],
[data-testid="stExpandSidebarButton"] {
    position: fixed !important;
    top: 14px !important;
    left: 14px !important;
    z-index: 999999 !important;
    display: flex !important;
    visibility: visible !important;
    align-items: center !important;
    justify-content: center !important;
    background: var(--bg-secondary) !important;
    border: 2px solid var(--border) !important;
    border-radius: 8px !important;
    color: var(--text-primary) !important;
    width: 40px !important;
    height: 40px !important;
    box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3) !important;
}

[data-testid="collapsedControl"] svg,
[data-testid="stExpandSidebarButton"] svg {
    color: var(--text-primary) !important;
    fill: var(--text-primary) !important;
}

[data-testid="collapsedControl"]:hover,
[data-testid="stExpandSidebarButton"]:hover {
    background: var(--bg-tertiary) !important;
    border-color: var(--accent) !important;
}'''

content = content.replace(old_css, new_css)

with open('phase2/dashboard_v2.py', 'w') as f:
    f.write(content)

print('Done')
