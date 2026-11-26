package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestValidateLoopback(t *testing.T) {
	ok := []string{"127.0.0.1:12890", "localhost:12890", "[::1]:12890"}
	for _, addr := range ok {
		if err := validateLoopback(addr); err != nil {
			t.Errorf("validateLoopback(%q) = %v, want nil", addr, err)
		}
	}
	bad := []string{"0.0.0.0:12890", "192.168.1.2:12890", "example.com:12890", "127.0.0.1"}
	for _, addr := range bad {
		if err := validateLoopback(addr); err == nil {
			t.Errorf("validateLoopback(%q) = nil, want error", addr)
		}
	}
}

func TestIsLoopbackRemote(t *testing.T) {
	for _, addr := range []string{"127.0.0.1:54321", "[::1]:54321"} {
		if !isLoopbackRemote(addr) {
			t.Errorf("isLoopbackRemote(%q) = false, want true", addr)
		}
	}
	for _, addr := range []string{"10.0.0.1:54321", "192.168.1.2:1", ""} {
		if isLoopbackRemote(addr) {
			t.Errorf("isLoopbackRemote(%q) = true, want false", addr)
		}
	}
}

func TestAuthorized(t *testing.T) {
	s := &service{token: "secret"}
	r := httptest.NewRequest(http.MethodPost, "/install_ffmpeg", nil)
	if s.authorized(r) {
		t.Fatal("request without token was authorized")
	}
	r.Header.Set(tokenHeader, "wrong")
	if s.authorized(r) {
		t.Fatal("request with wrong token was authorized")
	}
	r.Header.Set(tokenHeader, "secret")
	if !s.authorized(r) {
		t.Fatal("request with correct token was rejected")
	}

	empty := &service{}
	if !empty.authorized(r) {
		t.Fatal("tokenless service should allow loopback requests")
	}
}

func TestInstallRequiresPost(t *testing.T) {
	s := &service{token: "secret", started: time.Now()}
	req := httptest.NewRequest(http.MethodGet, "/install_ffmpeg", nil)
	req.RemoteAddr = "127.0.0.1:12345"
	rec := httptest.NewRecorder()
	s.handleInstallFfmpeg(rec, req)
	if rec.Code != http.StatusMethodNotAllowed {
		t.Fatalf("status = %d, want %d", rec.Code, http.StatusMethodNotAllowed)
	}
}

func TestInstallRejectsBadToken(t *testing.T) {
	s := &service{token: "secret", started: time.Now()}
	req := httptest.NewRequest(http.MethodPost, "/install_ffmpeg", nil)
	req.RemoteAddr = "127.0.0.1:12345"
	req.Header.Set(tokenHeader, "nope")
	rec := httptest.NewRecorder()
	s.handleInstallFfmpeg(rec, req)
	if rec.Code != http.StatusUnauthorized {
		t.Fatalf("status = %d, want %d", rec.Code, http.StatusUnauthorized)
	}
}

func TestInstallRejectsBusy(t *testing.T) {
	s := &service{token: "secret", started: time.Now()}
	s.busy.Store(true)
	req := httptest.NewRequest(http.MethodPost, "/install_ffmpeg", nil)
	req.RemoteAddr = "127.0.0.1:12345"
	req.Header.Set(tokenHeader, "secret")
	rec := httptest.NewRecorder()
	s.handleInstallFfmpeg(rec, req)
	if rec.Code != http.StatusConflict {
		t.Fatalf("status = %d, want %d", rec.Code, http.StatusConflict)
	}
}

func TestHealth(t *testing.T) {
	s := &service{token: "secret", started: time.Now()}
	req := httptest.NewRequest(http.MethodGet, "/health", nil)
	req.RemoteAddr = "127.0.0.1:12345"
	rec := httptest.NewRecorder()
	s.handleHealth(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("status = %d, want %d", rec.Code, http.StatusOK)
	}
	var got healthResponse
	if err := json.NewDecoder(rec.Body).Decode(&got); err != nil {
		t.Fatalf("decode health: %v", err)
	}
	if !got.OK || got.Service != serviceName {
		t.Fatalf("unexpected health payload: %+v", got)
	}
	if got.FixedCommand != "apt install ffmpeg -y" {
		t.Fatalf("fixed command = %q", got.FixedCommand)
	}
}

func TestLoopbackOnly(t *testing.T) {
	handler := loopbackOnly(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusNoContent)
	}))

	local := httptest.NewRequest(http.MethodGet, "/health", nil)
	local.RemoteAddr = "127.0.0.1:1"
	rec := httptest.NewRecorder()
	handler.ServeHTTP(rec, local)
	if rec.Code != http.StatusNoContent {
		t.Fatalf("loopback status = %d, want %d", rec.Code, http.StatusNoContent)
	}

	remote := httptest.NewRequest(http.MethodGet, "/health", nil)
	remote.RemoteAddr = "10.1.2.3:1"
	rec = httptest.NewRecorder()
	handler.ServeHTTP(rec, remote)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("remote status = %d, want %d", rec.Code, http.StatusForbidden)
	}
}

func TestTruncateLog(t *testing.T) {
	small := "hello\n"
	if got := truncateLog(small); got != small {
		t.Fatalf("truncateLog(small) = %q", got)
	}
	big := strings.Repeat("a", maxResponseLog+100) + "\nEND\n"
	got := truncateLog(big)
	if len(got) > maxResponseLog+32 {
		t.Fatalf("truncated log is still %d bytes", len(got))
	}
	if !strings.HasSuffix(got, "END\n") {
		t.Fatalf("truncated log lost the tail: %q", got[len(got)-20:])
	}
}
