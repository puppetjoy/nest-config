// Shared HIPRTC / freestanding Clang CUDA source. No caller-supplied code.
#ifdef __HIPCC__
#define INDEX (blockIdx.x * blockDim.x + threadIdx.x)
#define ADD(p,v) atomicAdd(p,v)
#else
#define __device__ __attribute__((device))
#define __global__ __attribute__((global))
#define INDEX (__nvvm_read_ptx_sreg_ctaid_x()*128 + __nvvm_read_ptx_sreg_tid_x())
#define ADD(p,v) asm volatile("red.global.add.f64 [%0], %1;" :: "l"(p), "d"(v) : "memory")
#endif
struct V { double x,y,z; };
inline __device__ V load(const double *p) { return {p[0],p[1],p[2]}; }
inline __device__ V operator-(V a,V b) { return {a.x-b.x,a.y-b.y,a.z-b.z}; }
inline __device__ V operator+(V a,V b) { return {a.x+b.x,a.y+b.y,a.z+b.z}; }
inline __device__ V operator*(double t,V a) { return {t*a.x,t*a.y,t*a.z}; }
inline __device__ double dot(V a,V b) { return a.x*b.x+a.y*b.y+a.z*b.z; }
inline __device__ V separation(V a,V b,V c,V p) {
    V e=b-a, f=c-a, q=p-a;
    double u=dot(e,q), v=dot(f,q);
    if (u<=0 && v<=0) return q;
    double w=dot(e,p-b), x=dot(f,p-b);
    if (w>=0 && x<=w) return p-b;
    double z=u*x-w*v;
    if (z<=0 && u>=0 && w<=0) return q-(u/(u-w))*e;
    double s=dot(e,p-c), t=dot(f,p-c);
    if (t>=0 && s<=t) return p-c;
    double y=s*v-u*t;
    if (y<=0 && v>=0 && t<=0) return q-(v/(v-t))*f;
    double h=w*t-s*x;
    if (h<=0 && x>=w && s>=t) return (p-b)-((x-w)/((x-w)+(s-t)))*(c-b);
    return q-(1/(h+y+z))*(y*e+z*f);
}
template<unsigned revision> inline __device__ void solve(const double *rows, double *out, unsigned n) {
    unsigned i=INDEX;
    if (i>=n) return;
    const double *r=rows+20*i;
    V a=load(r), b=load(r+3), c=load(r+6);
    V delta=separation(a,b,c,load(r+9));
    out[3*i]=delta.x; out[3*i+1]=delta.y; out[3*i+2]=delta.z;
    if (revision==2) out[3*n+i]=dot(delta,delta);
    double *force=out+(revision==2 ? 4 : 3)*n;
    V f=r[12]*(b-a)+r[13]*(c-a), g=r[14]*(b-a)+r[15]*(c-a);
    double l=dot(f,f), m=dot(f,g), h=dot(g,g), det=l*h-m*m;
    double d=det<0.49 ? 0.49 : det, inv=1/(d*d);
    V u=(1-h*inv)*f+(m*inv)*g, v=(m*inv)*f+(1-l*inv)*g;
    V fb=r[16]*(r[12]*u+r[14]*v), fc=r[16]*(r[13]*u+r[15]*v);
    for(int j=0;j<3;j++) {
        V value=j==0 ? (-1.0)*(fb+fc) : (j==1 ? fb : fc);
        double *p=force+3*(unsigned)r[17+j];
        ADD(p,value.x); ADD(p+1,value.y); ADD(p+2,value.z);
    }
}
extern "C" __global__ void sheet1(const double *rows, double *out, unsigned n) { solve<1>(rows,out,n); }
extern "C" __global__ void sheet2(const double *rows, double *out, unsigned n) { solve<2>(rows,out,n); }
