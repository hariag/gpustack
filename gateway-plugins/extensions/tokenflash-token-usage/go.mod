module go.tokenflash.local/gateway/extensions/tokenflash-token-usage

go 1.24.4

require (
	go.tokenflash.local/gateway/extensions/tokenflash-generic-proxy-router v0.0.0-00010101000000-000000000000
	github.com/higress-group/proxy-wasm-go-sdk v0.0.0-20251103120604-77e9cce339d2
	github.com/higress-group/wasm-go v1.0.10-0.20260120033417-1c84f010156d
	github.com/tidwall/gjson v1.18.0
	github.com/tidwall/sjson v1.2.5
)

require (
	github.com/davecgh/go-spew v1.1.1 // indirect
	github.com/google/uuid v1.6.0 // indirect
	github.com/pmezard/go-difflib v1.0.0 // indirect
	github.com/stretchr/testify v1.9.0 // indirect
	github.com/tetratelabs/wazero v1.7.2 // indirect
	github.com/tidwall/match v1.1.1 // indirect
	github.com/tidwall/pretty v1.2.1 // indirect
	github.com/tidwall/resp v0.1.1 // indirect
	gopkg.in/yaml.v3 v3.0.1 // indirect
)

// The tokenizer package lives under tokenflash-generic-proxy-router, which
// measures the request for tokenflash-lb's contextTokens condition; this
// plugin estimates the same request with the same estimator, and a second
// copy is how two estimates of one request drift apart. See the header of
// tokenflash-generic-proxy-router/tokenizer.
//
// tokenflash-lb is replaced too: the router module requires it for the wire
// contract, and a dependency's own replace directives do not apply to its
// consumers.
replace go.tokenflash.local/gateway/extensions/tokenflash-generic-proxy-router => ../tokenflash-generic-proxy-router

replace go.tokenflash.local/gateway/extensions/tokenflash-lb => ../tokenflash-lb
