package main

import (
	"context"
	"encoding/json"
	"log"
	"net"
	"os"
	"regexp"
	"strconv"
	"time"

	c "github.com/container-storage-interface/spec/lib/go/csi"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

type server struct {
	allowed map[string]string
	c.UnimplementedIdentityServer
	c.UnimplementedControllerServer
}

func (*server) GetPluginInfo(context.Context, *c.GetPluginInfoRequest) (*c.GetPluginInfoResponse, error) {
	return &c.GetPluginInfoResponse{Name: "canary.roost.eyrie", VendorVersion: "0.0.1"}, nil
}
func (*server) Probe(context.Context, *c.ProbeRequest) (*c.ProbeResponse, error) {
	return &c.ProbeResponse{}, nil
}
func (*server) GetPluginCapabilities(context.Context, *c.GetPluginCapabilitiesRequest) (*c.GetPluginCapabilitiesResponse, error) {
	return &c.GetPluginCapabilitiesResponse{Capabilities: []*c.PluginCapability{{Type: &c.PluginCapability_Service_{Service: &c.PluginCapability_Service{Type: c.PluginCapability_Service_CONTROLLER_SERVICE}}}}}, nil
}
func (*server) ControllerGetCapabilities(context.Context, *c.ControllerGetCapabilitiesRequest) (*c.ControllerGetCapabilitiesResponse, error) {
	return &c.ControllerGetCapabilitiesResponse{Capabilities: []*c.ControllerServiceCapability{{Type: &c.ControllerServiceCapability_Rpc{Rpc: &c.ControllerServiceCapability_RPC{Type: c.ControllerServiceCapability_RPC_CREATE_DELETE_VOLUME}}}}}, nil
}
func (*server) DeleteVolume(context.Context, *c.DeleteVolumeRequest) (*c.DeleteVolumeResponse, error) {
	return nil, status.Error(codes.FailedPrecondition, "retain only")
}

var name = regexp.MustCompile(`^pvc-[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}$`)

func (s *server) CreateVolume(ctx context.Context, r *c.CreateVolumeRequest) (*c.CreateVolumeResponse, error) {
	p := r.Parameters
	k := p["kind"]
	mode := c.VolumeCapability_AccessMode_SINGLE_NODE_WRITER
	fs := "ext4"
	if k == "files" {
		fs = "nfs4"
		mode = c.VolumeCapability_AccessMode_MULTI_NODE_MULTI_WRITER
	}
	if !name.MatchString(r.Name) ||
		r.Name != s.allowed[k] ||
		r.AccessibilityRequirements != nil ||
		len(r.MutableParameters) > 0 ||
		(k != "files" && k != "block") ||
		p["csi.storage.k8s.io/pvc/namespace"] != "roost-canary" ||
		p["csi.storage.k8s.io/pvc/name"] != k ||
		p["csi.storage.k8s.io/pv/name"] != r.Name ||
		len(p) != 4 ||
		len(r.VolumeCapabilities) != 1 ||
		r.VolumeCapabilities[0].GetMount() == nil ||
		r.VolumeCapabilities[0].GetAccessMode().GetMode() != mode ||
		r.CapacityRange.GetRequiredBytes() != 33554432 ||
		r.CapacityRange.GetLimitBytes() != 0 ||
		r.VolumeContentSource != nil ||
		len(r.Secrets) > 0 {
		return nil, status.Error(codes.InvalidArgument, "outside trial")
	}
	m := r.VolumeCapabilities[0].GetMount()
	if m.FsType != fs || len(m.MountFlags) != 0 || m.VolumeMountGroup != "" {
		return nil, status.Error(codes.InvalidArgument, "mount")
	}
	sock, e := net.DialTimeout("unix", "alloc.sock", time.Second)
	if e != nil {
		return nil, status.Error(codes.Unavailable, "broker")
	}
	defer sock.Close()
	sock.SetDeadline(time.Now().Add(45 * time.Second))
	var result struct {
		Guid    string
		Dataset string
		Quota   int64
	}
	if json.NewEncoder(sock).Encode([]string{k, r.Name}) != nil ||
		json.NewDecoder(sock).Decode(&result) != nil ||
		result.Dataset != "roost/eyrie/test/"+k+"/"+r.Name ||
		result.Quota != 67108864 ||
		!validGUID(result.Guid) {
		return nil, status.Error(codes.Internal, "allocation refused")
	}
	log.Print("allocated ", result.Dataset, " ", result.Guid)
	return &c.CreateVolumeResponse{Volume: &c.Volume{VolumeId: "test:" + k + ":" + r.Name + ":" + result.Guid, CapacityBytes: 33554432}}, nil
}
func validGUID(value string) bool {
	n, err := strconv.ParseUint(value, 10, 64)
	return err == nil && n != 0 && strconv.FormatUint(n, 10) == value
}
func main() {
	if len(os.Args) != 3 || os.Args[1] == os.Args[2] || !name.MatchString(os.Args[1]) || !name.MatchString(os.Args[2]) {
		log.Fatal("expected distinct files and block PV names")
	}
	l, e := net.Listen("unix", "csi.sock")
	if e != nil {
		log.Fatal(e)
	}
	s := grpc.NewServer(grpc.MaxRecvMsgSize(16384))
	v := &server{allowed: map[string]string{"files": os.Args[1], "block": os.Args[2]}}
	c.RegisterIdentityServer(s, v)
	c.RegisterControllerServer(s, v)
	log.Fatal(s.Serve(l))
}
