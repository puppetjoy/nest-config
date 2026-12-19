// Supervised CSI node endpoint. One supervisor per admitted grant; no registrar.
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
)

var vol, guid, suffix string
var validPod = regexp.MustCompile(`^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$`)
var validReceipt = regexp.MustCompile(`^[0-9a-f]{136}$`)

type node struct {
	c.UnimplementedIdentityServer
	c.UnimplementedNodeServer
	admitted string
	pod      string
	receipt  string
	mu       sync.Mutex
	input    *bufio.Reader
	target   string
	name     string
	readonly bool
}

func (n *node) GetPluginInfo(context.Context, *c.GetPluginInfoRequest) (*c.GetPluginInfoResponse, error) {
	driver := "lio.lab.invalid"
	if n.name == "kite" || n.name == "eagle" {
		driver = "block.roost.eyrie"
	}
	return &c.GetPluginInfoResponse{Name: driver, VendorVersion: "0.1.0"}, nil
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
	pod, end := strings.CutSuffix(pod, suffix)
	if !ok || !end || !validPod.MatchString(pod) || (n.admitted != "" && n.admitted != pod) {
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
	if r.VolumeId != vol || r.StagingTargetPath != "" || r.Readonly != n.readonly || len(r.Secrets) != 0 || len(r.PublishContext) != 1 || !validReceipt.MatchString(r.PublishContext["receipt"]) || len(r.VolumeContext) != 1 || r.VolumeContext["guid"] != guid || r.VolumeCapability.GetMount().GetFsType() != "ext4" || len(r.VolumeCapability.GetMount().GetMountFlags()) != 0 || r.VolumeCapability.GetMount().GetVolumeMountGroup() != "" || r.VolumeCapability.GetAccessMode().GetMode() != c.VolumeCapability_AccessMode_SINGLE_NODE_WRITER {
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

// The parent admits a fixed set of verified grants. Never derive a dial
// address from a kubelet request or retry an uncertain operation here.
type router struct {
	*node
	grants  map[string]string
	root    string
	grouped bool
}

func endpoint(root, handle, dataset string) string {
	return root + "/" + handle + "." + dataset + ".sock"
}
func (m *router) NodeGetInfo(context.Context, *c.NodeGetInfoRequest) (*c.NodeGetInfoResponse, error) {
	// Alternative host routes still share one exclusive iSCSI session.
	if !m.grouped && !strings.HasPrefix(m.name, "lab-") {
		return &c.NodeGetInfoResponse{NodeId: m.name, MaxVolumesPerNode: 1}, nil
	}
	return &c.NodeGetInfoResponse{NodeId: m.name, MaxVolumesPerNode: int64(len(m.grants))}, nil
}
func (m *router) dial(handle string) (*grpc.ClientConn, error) {
	dataset, ok := m.grants[handle]
	if !ok {
		return nil, status.Error(codes.InvalidArgument, "unknown volume")
	}
	return grpc.NewClient("unix://"+endpoint(m.root, handle, dataset), grpc.WithTransportCredentials(insecure.NewCredentials()), grpc.WithDisableRetry())
}
func (m *router) NodePublishVolume(ctx context.Context, r *c.NodePublishVolumeRequest) (*c.NodePublishVolumeResponse, error) {
	if len(r.Secrets) != 0 || len(r.VolumeContext) != 1 || r.VolumeContext["guid"] != m.grants[r.VolumeId] {
		return nil, status.Error(codes.InvalidArgument, "outside grant")
	}
	conn, err := m.dial(r.VolumeId)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	return c.NewNodeClient(conn).NodePublishVolume(ctx, r)
}
func (m *router) NodeUnpublishVolume(ctx context.Context, r *c.NodeUnpublishVolumeRequest) (*c.NodeUnpublishVolumeResponse, error) {
	conn, err := m.dial(r.VolumeId)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	return c.NewNodeClient(conn).NodeUnpublishVolume(ctx, r)
}
func validate(vol, guid string) {
	id, parseErr := strconv.ParseUint(guid, 10, 64)
	if !regexp.MustCompile(`^pvc-[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$`).MatchString(vol) || parseErr != nil || id == 0 || strconv.FormatUint(id, 10) != guid {
		log.Fatal("invalid grant identity")
	}
}

// Only the supervisor selects the kubelet tree, never a CSI request.
func worker() string {
	h := os.Getenv("h")
	if h != "eagle" && h != "kite" {
		log.Fatal("node")
	}
	switch os.Getenv("kubelet") {
	case "":
		return "lab-" + h
	case "host":
		return h
	default:
		log.Fatal("unknown kubelet")
		return ""
	}
}
func route(args []string) {
	if len(args) < 2 || len(args)%2 != 0 || len(args) > 128 {
		log.Fatal("grant pairs required")
	}
	dir, err := os.Getwd()
	if err != nil {
		log.Fatal(err)
	}
	name := worker()
	m := &router{node: &node{name: name}, root: dir, grants: make(map[string]string)}
	mode := "routing"
	if group := os.Getenv("groupSize"); group != "" {
		if strings.HasPrefix(name, "lab-") || len(args) < 4 || len(args) > 64 || group != strconv.Itoa(len(args)/2) {
			log.Fatal("invalid grouped routes")
		}
		m.grouped = true
		mode = "grouped"
	}
	seen := make(map[string]bool)
	for i := 0; i < len(args); i += 2 {
		handle, dataset := args[i], args[i+1]
		validate(handle, dataset)
		if m.grants[handle] != "" || seen[dataset] || len(endpoint(dir, handle, dataset)) >= 108 {
			log.Fatal("ambiguous or inaccessible grant")
		}
		seen[dataset] = true
		m.grants[handle] = dataset
	}
	l, err := net.Listen("unix", dir+"/node.sock")
	if err != nil {
		log.Fatal(err)
	}
	defer l.Close()
	g := grpc.NewServer(grpc.MaxRecvMsgSize(16384), grpc.MaxConcurrentStreams(64))
	c.RegisterNodeServer(g, m)
	c.RegisterIdentityServer(g, m)
	fmt.Println(mode, len(m.grants))
	log.Fatal(g.Serve(l))
}
func main() {
	if len(os.Args) > 1 && os.Args[1] == "route" {
		route(os.Args[2:])
		return
	}
	if len(os.Args) != 4 {
		log.Fatal("operation, volume handle and dataset GUID required")
	}
	vol, guid = os.Args[2], os.Args[3]
	validate(vol, guid)
	if os.Getenv("target") != "iqn.2026-12.me.joyfullee:dc179:"+vol {
		log.Fatal("target mismatch")
	}
	dir, err := os.Getwd()
	if err != nil {
		log.Fatal(err)
	}
	name := worker()
	prefix := dir + "/private/pods/"
	admitted := os.Getenv("admittedPod")
	if name == "kite" || name == "eagle" {
		// In receipt mode the private broker authenticates the exact
		// kubelet pod UUID and attachment together before login.
		if admitted == "receipt" && os.Getenv("resumePod") == "" {
			admitted = ""
		} else if !validPod.MatchString(admitted) {
			log.Fatal("missing pod grant")
		}
		prefix = "/var/lib/kubelet/pods/"
	} else if admitted != "" {
		log.Fatal("unexpected host grant")
	}
	suffix = "/volumes/kubernetes.io~csi/" + vol + "/mount"
	if os.Args[1] != "serve" {
		log.Fatal("invalid operation")
	}
	mode := os.Getenv("access")
	if mode != "ro" && mode != "rw" {
		log.Fatal("missing access policy")
	}
	l, e := net.Listen("unix", endpoint(dir, vol, guid))
	if e != nil {
		log.Fatal(e)
	}
	defer l.Close()
	n := &node{target: prefix, admitted: admitted, readonly: mode == "ro", name: name, input: bufio.NewReader(os.Stdin)}
	if pod := os.Getenv("resumePod"); pod != "" {
		line, err := n.input.ReadString('\n')
		if err != nil || (admitted != "" && admitted != pod) || !validPod.MatchString(pod) || !validReceipt.MatchString(strings.TrimSuffix(line, "\n")) {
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
