package httptrust

import "github.com/gorilla/websocket"

// The Feishu SDK obtains its gateway URL over HTTP, then connects through
// Gorilla's default dialer. Both stages need the same verified roots.
func init() {
	if win7Roots == nil {
		return
	}
	dialer := *websocket.DefaultDialer
	dialer.TLSClientConfig = configureTLS(dialer.TLSClientConfig, win7Roots, win7Blocked)
	websocket.DefaultDialer = &dialer
}
