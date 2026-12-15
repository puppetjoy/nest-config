package main

import (
	"context"
	"encoding/json"

	"fmt"
	c "github.com/container-storage-interface/spec/lib/go/csi"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/status"
	"log"
	"os"
	"strings"
	"time"
)

type request struct {
	Handle, Target string
	Attributes     map[string]string
}

func must(e error) {
	if e != nil {
		log.Fatal(e)
	}
}
func main() {
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	conn, e := grpc.NewClient("unix://"+os.Args[2], grpc.WithTransportCredentials(insecure.NewCredentials()))
	must(e)
	defer conn.Close()
	cl := c.NewNodeClient(conn)
	info, e := cl.NodeGetInfo(ctx, &c.NodeGetInfoRequest{}, grpc.WaitForReady(true))
	must(e)
	if info.NodeId != os.Args[3] {
		panic("node")
	}
	var a request
	must(json.NewDecoder(os.Stdin).Decode(&a))
	m := "ext4"
	mode := c.VolumeCapability_AccessMode_SINGLE_NODE_WRITER
	if strings.HasPrefix(a.Handle, "test:files:") {
		m = "nfs4"
		mode = c.VolumeCapability_AccessMode_MULTI_NODE_MULTI_WRITER
	}
	p := &c.NodePublishVolumeRequest{VolumeId: a.Handle, TargetPath: a.Target, VolumeContext: a.Attributes, VolumeCapability: &c.VolumeCapability{AccessType: &c.VolumeCapability_Mount{Mount: &c.VolumeCapability_MountVolume{FsType: m}}, AccessMode: &c.VolumeCapability_AccessMode{Mode: mode}}}
	p.Readonly = true
	_, e = cl.NodePublishVolume(ctx, p)
	if status.Code(e) != codes.InvalidArgument {
		panic("readonly")
	}
	p.Readonly = false
	p.TargetPath += "x"
	_, e = cl.NodePublishVolume(ctx, p)
	if status.Code(e) != codes.FailedPrecondition {
		panic("path")
	}
	p.TargetPath = a.Target
	for i := 0; i < 2; i++ {
		_, e = cl.NodePublishVolume(ctx, p)
		must(e)
	}
	must(os.WriteFile(a.Target+"/proof", []byte(info.NodeId), 0600))
	for i := 0; i < 2; i++ {
		_, e = cl.NodeUnpublishVolume(ctx, &c.NodeUnpublishVolumeRequest{VolumeId: a.Handle, TargetPath: a.Target})
		must(e)
	}
	fmt.Println(info.NodeId, m, "RPC passed")
}