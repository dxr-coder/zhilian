// 功能：前端入口——挂载 React 根
// 数据流向：main → App → 路由页 → lib/api → Java:8081
import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import './index.css'

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
)
