package main
import (
 "context"
 "log"
 "os"
 "time"
 "google.golang.org/grpc"
 "google.golang.org/grpc/credentials/insecure"
 api "k8s.io/kubelet/pkg/apis/pluginregistration/v1"
)
func main(){
 ctx,cancel:=context.WithTimeout(context.Background(),5*time.Second);defer cancel()
 conn,e:=grpc.NewClient("unix://"+os.Args[1],grpc.WithTransportCredentials(insecure.NewCredentials()));if e!=nil{log.Fatal(e)};defer conn.Close()
 cl:=api.NewRegistrationClient(conn);info,e:=cl.GetInfo(ctx,&api.InfoRequest{},grpc.WaitForReady(true));if e!=nil{log.Fatal(e)}
 if info.Name!="canary.roost.eyrie"||info.Endpoint!="/var/lib/kubelet/plugins/canary.roost.eyrie/csi.sock"||info.Type!="CSIPlugin"||len(info.SupportedVersions)!=1||info.SupportedVersions[0]!="1.0.0"{log.Fatal(info)}
 _,e=cl.NotifyRegistrationStatus(ctx,&api.RegistrationStatus{PluginRegistered:true});if e!=nil{log.Fatal(e)};log.Print(info)
}