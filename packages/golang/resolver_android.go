//go:build android

package net

import (
	"os"
	"path/filepath"
)

func luminaDNSPath(name string) string {
	for _, key := range []string{"LUMINA_ROOT", "PREFIX"} {
		if root := os.Getenv(key); filepath.IsAbs(root) {
			return filepath.Join(root, "etc", name)
		}
	}
	if exe, err := os.Executable(); err == nil {
		for dir := filepath.Dir(exe); dir != filepath.Dir(dir); dir = filepath.Dir(dir) {
			if _, err := os.Stat(filepath.Join(dir, "etc", "resolv.conf")); err == nil {
				return filepath.Join(dir, "etc", name)
			}
		}
	}
	return filepath.Join("/etc", name)
}
