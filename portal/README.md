# SOC 统一门户(部署到 114 `/var/www/portal/`,域名 soc.wyidc.xyz)

单端口(nginx 443/88)统一入口 + cookie 登录,聚合板子/LiDAR/毫米波/语音/地图等边缘服务。

- `index.html` — 门户主页(SOC 亮色主题,各服务卡片)
- `login.html` — 集成登录页(POST /auth/login,替代浏览器 basic-auth 弹窗)
- `humanthere.html` — 毫米波「光斑灯条 HUMANTHERE」:走廊雷达扇形图 + 虚拟 WS2812 光斑条,
  读 `/api/ws` 的 `mmwave_update`。支持 App「放点模拟」同步(带 `sim` 帧)。

服务端配套(仅在 114 服务器,含密钥不入公共仓库):
`/root/portal-auth/authd.py`(cookie 鉴权)、`/etc/nginx/snippets/portal-*.conf`。
