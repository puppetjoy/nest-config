// Private lab CSI node endpoint. One verified grant per process; no registrar.
package main

import (
	"bufio"
	"context"
	"fmt"
	c "github.com/container-storage-interface/spec/lib/go/csi"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/credentials/insecure"
	"google.golang.org/grpc/status"
	"log"
	"net"
	"os"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
)

var vol, guid, staging string
var validPod = regexp.MustCompile(`^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$`)
var validReceipt = regexp.MustCompile(`^[0-9a-f]{136}$`)

type node struct {
	c.UnimplementedIdentityServer
	c.UnimplementedNodeServer
	pod     string
	receipt string
	mu      sync.Mutex
	input   *bufio.Reader
	target  string
	name    string
}

func (*node) GetPluginInfo(context.Context, *c.GetPluginInfoRequest) (*c.GetPluginInfoResponse, error) {
	return &c.GetPluginInfoResponse{Name: "lio.lab.invalid", VendorVersion: "0.1.0"}, nil
}
func (*node) Probe(context.Context, *c.ProbeRequest) (*c.ProbeResponse, error) {
	return &c.ProbeResponse{}, nil
}
func (*node) GetPluginCapabilities(context.Context, *c.GetPluginCapabilitiesRequest) (*c.GetPluginCapabilitiesResponse, error) {
	return &c.GetPluginCapabilitiesResponse{}, nil
}
func (*node) NodeGetCapabilities(context.Context, *c.NodeGetCapabilitiesRequest) (*c.NodeGetCapabilitiesResponse, error) {
	return &c.NodeGetCapabilitiesResponse{}, nil
}
func (n *node) NodeGetInfo(context.Context, *c.NodeGetInfoRequest) (*c.NodeGetInfoResponse, error) {
	return &c.NodeGetInfoResponse{NodeId: n.name, MaxVolumesPerNode: 1}, nil
}
func (n *node) action(ctx context.Context, op, receipt, path string) error {
	n.mu.Lock()
	defer n.mu.Unlock()
	if ctx.Err() != nil {
		return status.FromContextError(ctx.Err()).Err()
	}
	pod, ok := strings.CutPrefix(path, n.target)
	if !ok || !validPod.MatchString(pod) {
		return status.Error(codes.InvalidArgument, "outside publish directory")
	}
	if op == "publish" {
		if n.pod != "" && n.pod != pod {
			return status.Error(codes.FailedPrecondition, "another pod is mapped")
		}
		if n.receipt == "" {
			fmt.Println("authorize", receipt)
			reply, err := n.input.ReadString('\n')
			if err == nil && reply == "deny\n" {
				return status.Error(codes.PermissionDenied, "invalid receipt")
			}
			if err != nil || reply != "authorized\n" {
				log.Fatal("authorization unavailable")
			}
			n.receipt = receipt
		} else if receipt != n.receipt {
			return status.Error(codes.PermissionDenied, "different attachment")
		}
	} else if n.pod != pod {
		return nil
	}
	fmt.Println(op, pod)
	reply, err := n.input.ReadString('\n')
	if err != nil || reply != "ok\n" {
		log.Fatal("grant supervisor unavailable")
	}
	if op == "publish" {
		n.pod = pod
	} else {
		n.pod = ""
	}
	return nil
}
func (n *node) NodePublishVolume(ctx context.Context, r *c.NodePublishVolumeRequest) (*c.NodePublishVolumeResponse, error) {
	if r.VolumeId != vol || (r.StagingTargetPath != "" && r.StagingTargetPath != staging) || r.Readonly || len(r.Secrets) != 0 || len(r.PublishContext) != 1 || !validReceipt.MatchString(r.PublishContext["receipt"]) || len(r.VolumeContext) != 1 || r.VolumeContext["guid"] != guid || r.VolumeCapability.GetBlock() == nil || r.VolumeCapability.GetAccessMode().GetMode() != c.VolumeCapability_AccessMode_SINGLE_NODE_WRITER {
		return nil, status.Error(codes.InvalidArgument, "outside grant")
	}
	return &c.NodePublishVolumeResponse{}, n.action(ctx, "publish", r.PublishContext["receipt"], r.TargetPath)
}
func (n *node) NodeUnpublishVolume(ctx context.Context, r *c.NodeUnpublishVolumeRequest) (*c.NodeUnpublishVolumeResponse, error) {
	if r.VolumeId != vol {
		return nil, status.Error(codes.InvalidArgument, "outside grant")
	}
	return &c.NodeUnpublishVolumeResponse{}, n.action(ctx, "unpublish", "", r.TargetPath)
}
func main() {
	if len(os.Args) != 4 {
		log.Fatal("operation, volume handle and dataset GUID required")
	}
	vol, guid = os.Args[2], os.Args[3]
	id, parseErr := strconv.ParseUint(guid, 10, 64)
	if !regexp.MustCompile(`^pvc-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$`).MatchString(vol) || parseErr != nil || id == 0 || strconv.FormatUint(id, 10) != guid {
		log.Fatal("invalid grant identity")
	}
	if os.Getenv("target") != "iqn.2026-12.me.joyfullee:dc179:"+vol {
		log.Fatal("target mismatch")
	}
	dir, err := os.Getwd()
	if err != nil {
		log.Fatal(err)
	}
	name := "lab-" + os.Getenv("h")
	if name != "lab-eagle" && name != "lab-kite" {
		log.Fatal("node")
	}
	root := dir + "/private/plugins/kubernetes.io/csi/volumeDevices/"
	staging = root + "staging/" + vol
	prefix := root + "publish/" + vol + "/"
	path := prefix + os.Getenv("pod")
	socket := dir + "/node.sock"
	if os.Args[1] == "serve" {
		l, e := net.Listen("unix", socket)
		if e != nil {
			log.Fatal(e)
		}
		defer l.Close()
		n := &node{target: prefix, name: name, input: bufio.NewReader(os.Stdin)}
		if pod := os.Getenv("resumePod"); pod != "" {
			line, err := n.input.ReadString('\n')
			if err != nil || !validPod.MatchString(pod) || !validReceipt.MatchString(strings.TrimSuffix(line, "\n")) {
				log.Fatal("invalid recovery state")
			}
			n.pod, n.receipt = pod, strings.TrimSuffix(line, "\n")
		}
		g := grpc.NewServer(grpc.MaxRecvMsgSize(16384))
		c.RegisterNodeServer(g, n)
		c.RegisterIdentityServer(g, n)
		fmt.Println("ready")
		log.Fatal(g.Serve(l))
	}
	conn, e := grpc.NewClient("unix://"+socket, grpc.WithTransportCredentials(insecure.NewCredentials()))
	if e != nil {
		log.Fatal(e)
	}
	defer conn.Close()
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	client := c.NewNodeClient(conn)
	info, e := client.NodeGetInfo(ctx, &c.NodeGetInfoRequest{})
	if e != nil || info.NodeId != name {
		log.Fatal("node mismatch")
	}
	raw, err := os.ReadFile("receipt")
	if err != nil || !regexp.MustCompile(`^[0-9a-f]{136}$`).Match(raw) {
		log.Fatal("invalid attachment receipt")
	}
	receipt := string(raw)
	req := &c.NodePublishVolumeRequest{VolumeId: vol, TargetPath: path, StagingTargetPath: staging, PublishContext: map[string]string{"receipt": receipt}, VolumeContext: map[string]string{"guid": guid}, VolumeCapability: &c.VolumeCapability{AccessType: &c.VolumeCapability_Block{Block: &c.VolumeCapability_BlockVolume{}}, AccessMode: &c.VolumeCapability_AccessMode{Mode: c.VolumeCapability_AccessMode_SINGLE_NODE_WRITER}}}
	switch os.Args[1] {
	case "collision":
		_, err := client.NodePublishVolume(ctx, req)
		if status.Code(err) != codes.FailedPrecondition {
			log.Fatal("collision not refused")
		}
	case "corrupt":
		last := receipt[135] ^ 1
		if last < '0' || last > '9' {
			last = '0'
		}
		req.PublishContext["receipt"] = receipt[:135] + string(last)
		_, fail := client.NodePublishVolume(ctx, req)
		if status.Code(fail) != codes.PermissionDenied {
			log.Fatal("tamper test failed")
		}
	case "publish":
		_, e = client.NodePublishVolume(ctx, req)
	case "unpublish":
		_, e = client.NodeUnpublishVolume(ctx, &c.NodeUnpublishVolumeRequest{VolumeId: vol, TargetPath: path})
	case "reject":
		_, err := client.NodeUnpublishVolume(ctx, &c.NodeUnpublishVolumeRequest{VolumeId: vol + "-stale", TargetPath: path})
		if status.Code(err) != codes.InvalidArgument {
			log.Fatal("stale unpublish")
		}
		plugin, err := c.NewIdentityClient(conn).GetPluginInfo(ctx, &c.GetPluginInfoRequest{})
		if err != nil || plugin.Name != "lio.lab.invalid" {
			log.Fatal("wrong driver")
		}
		for _, bad := range []func(){func() { req.TargetPath = prefix + "../" + os.Getenv("pod") }, func() { req.TargetPath = path; req.StagingTargetPath += "-bad" }, func() { req.StagingTargetPath = staging; req.PublishContext = nil }, func() { req.PublishContext = map[string]string{"receipt": "stale"} }, func() { req.PublishContext["receipt"] = receipt; req.PublishContext["extra"] = "x" }, func() { delete(req.PublishContext, "extra"); req.VolumeId += "-stale" }, func() { req.VolumeId = vol; req.Secrets = map[string]string{"unexpected": "value"} }, func() { req.Secrets = nil; req.TargetPath += ".bad" }, func() { req.TargetPath = path; req.VolumeContext["guid"] = "0" }, func() { req.VolumeContext["guid"] = guid; req.Readonly = true }, func() { req.Readonly = false; req.VolumeCapability = nil }} {
			bad()
			_, err := client.NodePublishVolume(ctx, req)
			if status.Code(err) != codes.InvalidArgument {
				log.Fatal("invalid request accepted or unavailable")
			}
		}
	default:
		log.Fatal("operation")
	}
	if e != nil {
		log.Fatal(e)
	}
}
