package main

import (
	"context"
	"encoding/json"
	"log"
	"net"
	"os"
	"strconv"
	"strings"
	"time"

	c "github.com/container-storage-interface/spec/lib/go/csi"
	"google.golang.org/grpc"

	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type node struct {
	c.UnimplementedIdentityServer
	c.UnimplementedNodeServer
	worker string
	broker net.Conn
	gate   chan struct{}
}

func (*node) GetPluginInfo(context.Context, *c.GetPluginInfoRequest) (*c.GetPluginInfoResponse, error) {
	return &c.GetPluginInfoResponse{Name: "canary.roost.eyrie", VendorVersion: "0.0.1"}, nil
}
func (*node) Probe(context.Context, *c.ProbeRequest) (*c.ProbeResponse, error) {
	return &c.ProbeResponse{}, nil
}
func (*node) GetPluginCapabilities(context.Context, *c.GetPluginCapabilitiesRequest) (*c.GetPluginCapabilitiesResponse, error) {
	return &c.GetPluginCapabilitiesResponse{}, nil
}
func (n *node) NodeGetInfo(context.Context, *c.NodeGetInfoRequest) (*c.NodeGetInfoResponse, error) {
	return &c.NodeGetInfoResponse{NodeId: n.worker}, nil
}
func (*node) NodeGetCapabilities(context.Context, *c.NodeGetCapabilitiesRequest) (*c.NodeGetCapabilitiesResponse, error) {
	return &c.NodeGetCapabilitiesResponse{}, nil
}

type request struct {
	Handle, Target, Action string
	Attributes             map[string]string
}

func (n *node) forward(ctx context.Context, r request) error {
	select {
	case n.gate <- struct{}{}:
		defer func() { <-n.gate }()
	default:
		return status.Error(codes.Aborted, "busy")
	}
	if ctx.Err() != nil {
		return status.FromContextError(ctx.Err()).Err()
	}
	if n.broker.SetDeadline(time.Now().Add(10*time.Second)) != nil {
		return status.Error(codes.Unavailable, "offline")
	}
	var reply string
	if json.NewEncoder(n.broker).Encode(r) != nil || json.NewDecoder(n.broker).Decode(&reply) != nil {
		n.broker.Close()
		return status.Error(codes.Unavailable, "broker failure")
	}
	if reply != "ok" {
		return status.Error(codes.FailedPrecondition, "not permitted")
	}
	return nil
}
func (n *node) NodePublishVolume(ctx context.Context, r *c.NodePublishVolumeRequest) (*c.NodePublishVolumeResponse, error) {
	v := r.VolumeCapability
	m := v.GetMount()
	mode := v.GetAccessMode().GetMode()
	if m == nil || m.VolumeMountGroup != "" || len(m.MountFlags) != 0 || r.Readonly || len(r.Secrets) != 0 || len(r.PublishContext) != 0 || r.StagingTargetPath != "" || len(r.VolumeContext) != 6 || !(strings.HasPrefix(r.VolumeId, "test:files:") && mode == c.VolumeCapability_AccessMode_MULTI_NODE_MULTI_WRITER && m.FsType == "nfs4" || strings.HasPrefix(r.VolumeId, "test:block:") && mode == c.VolumeCapability_AccessMode_SINGLE_NODE_WRITER && m.FsType == "ext4") {
		return nil, status.Error(codes.InvalidArgument, "outside canary")
	}
	if err := n.forward(ctx, request{r.VolumeId, r.TargetPath, "publish", r.VolumeContext}); err != nil {
		return nil, err
	}
	return &c.NodePublishVolumeResponse{}, nil
}
func (n *node) NodeUnpublishVolume(ctx context.Context, r *c.NodeUnpublishVolumeRequest) (*c.NodeUnpublishVolumeResponse, error) {
	if err := n.forward(ctx, request{r.VolumeId, r.TargetPath, "unpublish", nil}); err != nil {
		return nil, err
	}
	return &c.NodeUnpublishVolumeResponse{}, nil
}
func must(e error) {
	if e != nil {
		log.Fatal(e)
	}
}
func main() {
	if len(os.Args) != 4 {
		log.Fatal("usage: node worker socket fd")
	}
	worker := os.Args[1]
	if worker != "eagle" && worker != "kite" {
		log.Fatal("worker")
	}
	fd, err := strconv.ParseUint(os.Args[3], 10, 31)
	must(err)
	if fd < 3 {
		log.Fatal("broker fd")
	}
	f := os.NewFile(uintptr(fd), "broker")
	b, e := net.FileConn(f)
	must(e)
	f.Close()
	defer b.Close()
	listener, e := net.Listen("unix", os.Args[2])
	must(e)
	defer listener.Close()
	s := grpc.NewServer(grpc.MaxRecvMsgSize(16384))
	n := &node{worker: worker, broker: b, gate: make(chan struct{}, 1)}
	c.RegisterIdentityServer(s, n)
	c.RegisterNodeServer(s, n)
	must(s.Serve(listener))
}