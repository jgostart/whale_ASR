// Command run_dependence is a tiny loopback-only helper that installs
// ffmpeg on Debian/Ubuntu with a fixed apt command.
//
// The WhaleASR web backend runs as an unprivileged user inside the container,
// so it cannot call apt directly.  The browser's "apt install ffmpeg" button
// goes to the Python backend, which forwards the request to this service over
// 127.0.0.1.  The container entrypoint starts this service as root before it
// drops privileges for the Python process.
//
// Security properties:
//   - only binds to a loopback address (non-loopback addresses are refused);
//   - only accepts requests whose peer address is loopback;
//   - requests must carry DEPENDENCE_TOKEN when it is configured;
//   - the executed command is fixed, the request body is never used as input.
package main

import (
	"context"
	"crypto/subtle"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"os/exec"
	"os/signal"
	"runtime"
	"strings"
	"sync/atomic"
	"syscall"
	"time"
)

const (
	serviceName    = "run_dependence"
	serviceVersion = "1.0.0"
	defaultListen  = "127.0.0.1:12890"

	tokenHeader = "X-Dependence-Token"

	// installTimeout covers apt-get update + apt install on a slow network.
	// Keep it aligned with media.install_ffmpeg's default 1200s timeout.
	installTimeout = 20 * time.Minute
	// updateTimeout only covers the package-index refresh.
	updateTimeout = 5 * time.Minute

	maxResponseLog = 64 << 10
)

// The only install command this service will ever run.  Package names and
// switches are hard-coded; nothing from the HTTP request is interpolated.
var (
	installBinary = "apt"
	installArgs   = []string{"install", "ffmpeg", "-y"}
)

type service struct {
	token   string
	busy    atomic.Bool
	started time.Time
}

type healthResponse struct {
	OK           bool   `json:"ok"`
	Service      string `json:"service"`
	Version      string `json:"version"`
	Root         bool   `json:"root"`
	Platform     string `json:"platform"`
	Busy         bool   `json:"busy"`
	UptimeSec    int64  `json:"uptime_sec"`
	FixedCommand string `json:"fixed_command"`
}

type installResponse struct {
	OK            bool    `json:"ok"`
	Method        string  `json:"method"`
	Command       string  `json:"command"`
	ExitCode      int     `json:"exit_code"`
	ElapsedSec    float64 `json:"elapsed_sec"`
	Log           string  `json:"log"`
	Error         string  `json:"error,omitempty"`
	FfmpegPath    string  `json:"ffmpeg_path,omitempty"`
	FfmpegVersion string  `json:"ffmpeg_version,omitempty"`
}

type errorResponse struct {
	OK    bool   `json:"ok"`
	Error string `json:"error"`
	Hint  string `json:"hint,omitempty"`
}

func main() {
	listen := flag.String("listen", envOr("DEPENDENCE_LISTEN", defaultListen), "loopback address to listen on")
	showVersion := flag.Bool("version", false, "print version and exit")
	flag.Parse()

	if *showVersion {
		fmt.Printf("%s %s\n", serviceName, serviceVersion)
		return
	}
	if err := validateLoopback(*listen); err != nil {
		log.Fatalf("%s: %v", serviceName, err)
	}

	s := &service{
		token:   strings.TrimSpace(os.Getenv("DEPENDENCE_TOKEN")),
		started: time.Now(),
	}
	if s.token == "" {
		log.Printf("%s: WARNING: DEPENDENCE_TOKEN is empty; relying on loopback binding only", serviceName)
	}

	mux := http.NewServeMux()
	mux.HandleFunc("/health", s.handleHealth)
	mux.HandleFunc("/install_ffmpeg", s.handleInstallFfmpeg)
	mux.HandleFunc("/", s.handleIndex)

	srv := &http.Server{
		Addr:              *listen,
		Handler:           loopbackOnly(mux),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		IdleTimeout:       60 * time.Second,
		MaxHeaderBytes:    1 << 20,
		// No WriteTimeout: a real apt install can legitimately take minutes.
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	go func() {
		<-ctx.Done()
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = srv.Shutdown(shutdownCtx)
	}()

	log.Printf("%s %s listening on http://%s (root=%v, token=%v)",
		serviceName, serviceVersion, *listen, isRoot(), s.token != "")

	if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatalf("%s: %v", serviceName, err)
	}
}

func (s *service) handleIndex(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path != "/" {
		writeJSON(w, http.StatusNotFound, errorResponse{Error: "not found"})
		return
	}
	if r.Method != http.MethodGet {
		w.Header().Set("Allow", http.MethodGet)
		writeJSON(w, http.StatusMethodNotAllowed, errorResponse{Error: "method not allowed"})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"service": serviceName,
		"version": serviceVersion,
		"root":    isRoot(),
		"endpoints": []string{
			"GET /health",
			"POST /install_ffmpeg",
		},
	})
}

func (s *service) handleHealth(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", http.MethodGet)
		writeJSON(w, http.StatusMethodNotAllowed, errorResponse{Error: "method not allowed"})
		return
	}
	writeJSON(w, http.StatusOK, healthResponse{
		OK:           true,
		Service:      serviceName,
		Version:      serviceVersion,
		Root:         isRoot(),
		Platform:     runtime.GOOS,
		Busy:         s.busy.Load(),
		UptimeSec:    int64(time.Since(s.started).Seconds()),
		FixedCommand: installCommand(),
	})
}

func (s *service) handleInstallFfmpeg(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		w.Header().Set("Allow", http.MethodPost)
		writeJSON(w, http.StatusMethodNotAllowed, errorResponse{Error: "method not allowed"})
		return
	}
	if !s.authorized(r) {
		writeJSON(w, http.StatusUnauthorized, errorResponse{
			Error: "invalid or missing token",
			Hint:  "pass the value of DEPENDENCE_TOKEN in the " + tokenHeader + " header",
		})
		return
	}
	if !s.busy.CompareAndSwap(false, true) {
		writeJSON(w, http.StatusConflict, errorResponse{
			Error: "another install is already running",
			Hint:  "wait for the current apt install to finish",
		})
		return
	}
	defer s.busy.Store(false)

	if runtime.GOOS != "linux" {
		writeJSON(w, http.StatusNotImplemented, errorResponse{
			Error: "apt install is only supported on Linux",
			Hint:  "run this service inside the Debian/Ubuntu container",
		})
		return
	}
	if os.Geteuid() != 0 {
		writeJSON(w, http.StatusForbidden, errorResponse{
			Error: "run_dependence is not running as root",
			Hint:  "start the service with root privileges, or use the static ffmpeg download",
		})
		return
	}

	started := time.Now()
	// Deliberately not tied to r.Context(): killing apt/dpkg halfway because
	// the HTTP client disconnected could leave the package database broken.
	ctx, cancel := context.WithTimeout(context.Background(), installTimeout)
	defer cancel()

	logText, exitCode, errText := runInstall(ctx)
	path, version := detectFfmpeg(context.Background())

	resp := installResponse{
		OK:            errText == "",
		Method:        "apt",
		Command:       installCommand(),
		ExitCode:      exitCode,
		ElapsedSec:    round1(time.Since(started).Seconds()),
		Log:           truncateLog(logText),
		Error:         errText,
		FfmpegPath:    path,
		FfmpegVersion: version,
	}
	writeJSON(w, http.StatusOK, resp)
}

func (s *service) authorized(r *http.Request) bool {
	if s.token == "" {
		return true
	}
	got := r.Header.Get(tokenHeader)
	return subtle.ConstantTimeCompare([]byte(got), []byte(s.token)) == 1
}

// runInstall refreshes the package index and then runs the one fixed install
// command.  The image clears /var/lib/apt/lists to stay small, so the update
// is required for apt to find the ffmpeg package.
func runInstall(ctx context.Context) (logText string, exitCode int, errText string) {
	var out strings.Builder
	env := append(os.Environ(),
		"DEBIAN_FRONTEND=noninteractive",
		"APT_LISTCHANGES_FRONTEND=none",
		"NEEDRESTART_MODE=a",
		"LC_ALL=C",
		"LANG=C",
	)

	updateCtx, cancelUpdate := context.WithTimeout(ctx, updateTimeout)
	err := runCommand(updateCtx, "apt-get", []string{"update"}, env, &out)
	cancelUpdate()
	if err != nil {
		fmt.Fprintf(&out, "\n[apt-get update] %v\n", err)
	}

	if ctx.Err() != nil {
		return out.String(), -1, "安装超时或被取消"
	}

	err = runCommand(ctx, installBinary, installArgs, env, &out)
	if err == nil {
		return out.String(), 0, ""
	}

	var exitErr *exec.ExitError
	switch {
	case errors.As(err, &exitErr):
		return out.String(), exitErr.ExitCode(), fmt.Sprintf("%s failed: %v", installCommand(), err)
	case errors.Is(ctx.Err(), context.DeadlineExceeded):
		return out.String(), -1, "安装超时（20 分钟）"
	case errors.Is(ctx.Err(), context.Canceled):
		return out.String(), -1, "安装已取消"
	default:
		return out.String(), -1, err.Error()
	}
}

func runCommand(ctx context.Context, name string, args []string, env []string, out *strings.Builder) error {
	cmd := exec.CommandContext(ctx, name, args...)
	cmd.Env = env
	data, err := cmd.CombinedOutput()
	if len(data) > 0 {
		out.Write(data)
		if data[len(data)-1] != '\n' {
			out.WriteByte('\n')
		}
	}
	return err
}

func detectFfmpeg(parent context.Context) (path, version string) {
	path, err := exec.LookPath("ffmpeg")
	if err != nil {
		return "", ""
	}
	ctx, cancel := context.WithTimeout(parent, 5*time.Second)
	defer cancel()
	data, err := exec.CommandContext(ctx, path, "-version").Output()
	if err != nil {
		return path, ""
	}
	line, _, _ := strings.Cut(string(data), "\n")
	return path, strings.TrimSpace(line)
}

func isRoot() bool {
	return runtime.GOOS == "linux" && os.Geteuid() == 0
}

func installCommand() string {
	return installBinary + " " + strings.Join(installArgs, " ")
}

func truncateLog(s string) string {
	if len(s) <= maxResponseLog {
		return strings.ToValidUTF8(s, "")
	}
	s = s[len(s)-maxResponseLog:]
	s = strings.ToValidUTF8(s, "")
	// Drop the first partial line left by byte-based truncation.
	if i := strings.IndexByte(s, '\n'); i >= 0 {
		s = s[i+1:]
	}
	return "…(日志已截断)\n" + s
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

// loopbackOnly rejects requests that did not originate from the loopback
// interface, even if the listener was misconfigured to bind elsewhere.
func loopbackOnly(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if !isLoopbackRemote(r.RemoteAddr) {
			writeJSON(w, http.StatusForbidden, errorResponse{Error: "only loopback clients are allowed"})
			return
		}
		next.ServeHTTP(w, r)
	})
}

func isLoopbackRemote(remoteAddr string) bool {
	host, _, err := net.SplitHostPort(remoteAddr)
	if err != nil {
		host = remoteAddr
	}
	ip := net.ParseIP(strings.Trim(host, "[]"))
	return ip != nil && ip.IsLoopback()
}

func validateLoopback(addr string) error {
	host, _, err := net.SplitHostPort(addr)
	if err != nil {
		return fmt.Errorf("invalid listen address %q: %w", addr, err)
	}
	if strings.EqualFold(host, "localhost") {
		return nil
	}
	ip := net.ParseIP(strings.Trim(host, "[]"))
	if ip == nil || !ip.IsLoopback() {
		return fmt.Errorf("refusing non-loopback listen address %q (only 127.0.0.1 / ::1)", addr)
	}
	return nil
}

func envOr(key, fallback string) string {
	if value := strings.TrimSpace(os.Getenv(key)); value != "" {
		return value
	}
	return fallback
}

func round1(v float64) float64 {
	return float64(int64(v*10+0.5)) / 10
}
