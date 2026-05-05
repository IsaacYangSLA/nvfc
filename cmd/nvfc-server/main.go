package main

import (
	"log"
	"net/http"
	"os"

	"github.com/IsaacYangSLA/nvfc/internal/tracker"
)

func main() {
	addr := os.Getenv("NVFC_ADDR")
	if addr == "" {
		addr = ":8000"
	}

	server := tracker.NewServer(tracker.NewMemoryStore(), tracker.S3ConfigFromEnv())
	log.Printf("nvfc Go tracker listening on %s", addr)
	log.Fatal(http.ListenAndServe(addr, server))
}
