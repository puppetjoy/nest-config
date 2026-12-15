// Single-shot CSI client for the two synthetic claims. No cluster credentials.
package main

import (
	"context"
	"fmt"
	"log"
	"os"
	"time"

	c "github.com/container-storage-interface/spec/lib/go/csi"
	"google.golang.org/grpc"
	"google.golang.org/grpc/credentials/insecure"
)

func main() {
	if len(os.Args) != 4 {
		log.Fatal("expected socket, kind, PV name")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Second)
	defer cancel()
	conn, err := grpc.NewClient("unix://"+os.Args[1], grpc.WithTransportCredentials(insecure.NewCredentials()))
	if err != nil {
		log.Fatal(err)
	}
	defer conn.Close()
	kind, name := os.Args[2], os.Args[3]
	mode, fs := c.VolumeCapability_AccessMode_SINGLE_NODE_WRITER, "ext4"
	if kind == "files" {
		mode, fs = c.VolumeCapability_AccessMode_MULTI_NODE_MULTI_WRITER, "nfs4"
	}
	req := &c.CreateVolumeRequest{
		Name:               name,
		Parameters:         map[string]string{"kind": kind, "csi.storage.k8s.io/pvc/namespace": "roost-canary", "csi.storage.k8s.io/pvc/name": kind, "csi.storage.k8s.io/pv/name": name},
		CapacityRange:      &c.CapacityRange{RequiredBytes: 32 << 20},
		VolumeCapabilities: []*c.VolumeCapability{{AccessMode: &c.VolumeCapability_AccessMode{Mode: mode}, AccessType: &c.VolumeCapability_Mount{Mount: &c.VolumeCapability_MountVolume{FsType: fs}}}},
	}
	resp, err := c.NewControllerClient(conn).CreateVolume(ctx, req, grpc.WaitForReady(true))
	if err != nil {
		log.Fatal(err)
	}
	if resp.GetVolume().GetCapacityBytes() != 32<<20 {
		log.Fatal("capacity mismatch")
	}
	fmt.Println(resp.Volume.VolumeId)
}
