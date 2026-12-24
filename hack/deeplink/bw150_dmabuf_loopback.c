#define _POSIX_C_SOURCE 200809L
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <unistd.h>
#include <time.h>
#include <errno.h>
#include <ctype.h>
#include <dlfcn.h>
#include <infiniband/verbs.h>

enum { LEN=1024*1024 };
static int (*hcount)(int*),(*hset)(int),(*hpci)(char*,int,int),(*hmalloc)(void**,size_t),(*hfree)(void*),(*hcopy)(void*,const void*,size_t,int),(*hsync)(void),(*hfd)(int*,void*,size_t,int,unsigned long long);
#define HC(expr) do {int z=(expr); if(z){fprintf(stderr,"HIP_FAILURE %s rc=%d\n",#expr,z);goto done;}}while(0)
#define CK(expr) do {if(!(expr)){fprintf(stderr,"CHECK_FAILURE %s line=%d errno=%d (%s)\n",#expr,__LINE__,errno,strerror(errno));goto done;}}while(0)

static int init_qp(struct ibv_qp *q){
 struct ibv_qp_attr a={0}; a.qp_state=IBV_QPS_INIT;a.pkey_index=0;a.port_num=1;a.qp_access_flags=IBV_ACCESS_REMOTE_READ|IBV_ACCESS_REMOTE_WRITE|IBV_ACCESS_LOCAL_WRITE;
 return ibv_modify_qp(q,&a,IBV_QP_STATE|IBV_QP_PKEY_INDEX|IBV_QP_PORT|IBV_QP_ACCESS_FLAGS);
}
static int to_rtr(struct ibv_qp*q,struct ibv_qp*peer,union ibv_gid gid,int idx,int psn,enum ibv_mtu mtu){
 struct ibv_qp_attr a={0};a.qp_state=IBV_QPS_RTR;a.path_mtu=mtu;a.dest_qp_num=peer->qp_num;a.rq_psn=psn;a.max_dest_rd_atomic=1;a.min_rnr_timer=12;
 a.ah_attr.is_global=1;a.ah_attr.port_num=1;a.ah_attr.grh.dgid=gid;a.ah_attr.grh.sgid_index=idx;a.ah_attr.grh.hop_limit=1;
 return ibv_modify_qp(q,&a,IBV_QP_STATE|IBV_QP_AV|IBV_QP_PATH_MTU|IBV_QP_DEST_QPN|IBV_QP_RQ_PSN|IBV_QP_MAX_DEST_RD_ATOMIC|IBV_QP_MIN_RNR_TIMER);
}
static int to_rts(struct ibv_qp*q,int psn){
 struct ibv_qp_attr a={0};a.qp_state=IBV_QPS_RTS;a.timeout=14;a.retry_cnt=3;a.rnr_retry=3;a.sq_psn=psn;a.max_rd_atomic=1;
 return ibv_modify_qp(q,&a,IBV_QP_STATE|IBV_QP_TIMEOUT|IBV_QP_RETRY_CNT|IBV_QP_RNR_RETRY|IBV_QP_SQ_PSN|IBV_QP_MAX_QP_RD_ATOMIC);
}
static int send_write(struct ibv_qp*q,struct ibv_cq*cq,void*src,struct ibv_mr*sm,void*dst,struct ibv_mr*dm,size_t n,uint64_t wrid){
 struct ibv_sge s={.addr=(uint64_t)(uintptr_t)src,.length=(uint32_t)n,.lkey=sm->lkey};
 struct ibv_send_wr w={0},*bad=NULL;w.wr_id=wrid;w.sg_list=&s;w.num_sge=1;w.opcode=IBV_WR_RDMA_WRITE;w.send_flags=IBV_SEND_SIGNALED;w.wr.rdma.remote_addr=(uint64_t)(uintptr_t)dst;w.wr.rdma.rkey=dm->rkey;
 int rc=ibv_post_send(q,&w,&bad);if(rc){fprintf(stderr,"POST_SEND_FAILURE rc=%d\n",rc);return -1;}
 struct timespec t={.tv_sec=0,.tv_nsec=1000000};
 for(int i=0;i<5000;i++){
  struct ibv_wc wc={0};int c=ibv_poll_cq(cq,1,&wc);
  if(c<0)return -1;
  if(c==1){
   if(wc.status!=IBV_WC_SUCCESS||wc.wr_id!=wrid||wc.opcode!=IBV_WC_RDMA_WRITE){fprintf(stderr,"COMPLETION_FAILURE status=%s opcode=%d vendor_err=%u\n",ibv_wc_status_str(wc.status),wc.opcode,wc.vendor_err);return -1;}
   printf("RDMA_WRITE_CQE_OK bytes=%zu wrid=%lu\n",n,(unsigned long)wrid);return 0;
  }
  nanosleep(&t,NULL);
 }
 fprintf(stderr,"CQ_TIMEOUT\n");return -1;
}
static void pattern(unsigned char*p,size_t n,int salt){for(size_t i=0;i<n;i++)p[i]=(unsigned char)((i*131U+(i>>8)*17U+(unsigned)salt*29U)&255U);}
int main(int argc,char **argv){
 if(argc!=6){fprintf(stderr,"Usage: %s <local-nic> <local-RoCEv2-gid-index> <expected-pci0> <expected-pci1> <absolute-hip-library>\n",argv[0]);return 2;}
 for(const char *c=argv[1];*c;c++)if(!isalnum((unsigned char)*c)&&*c!='_'&&*c!='-'&&*c!='.'){fprintf(stderr,"Invalid NIC name\n");return 2;}
 char *end=NULL;errno=0;long gi=strtol(argv[2],&end,10);if(errno||!end||*end||gi<0||gi>255||argv[2][0]==0||argv[5][0]!='/'){fprintf(stderr,"Invalid GID index or HIP library\n");return 2;}
 char gid_type_path[512],gid_type[64];int plen=snprintf(gid_type_path,sizeof(gid_type_path),"/sys/class/infiniband/%s/ports/1/gid_attrs/types/%ld",argv[1],gi);if(plen<0||(size_t)plen>=sizeof(gid_type_path))return 2;
 FILE *gf=fopen(gid_type_path,"r");if(!gf)return 2;char *gt=fgets(gid_type,sizeof(gid_type),gf);fclose(gf);if(!gt||strncmp(gid_type,"RoCE v2",7)){fprintf(stderr,"Expected an active local RoCE v2 GID\n");return 2;}

 setvbuf(stdout,NULL,_IONBF,0);
 int rc=1,n=0,cnt=-1,idx=(int)gi,fd[2]={-1,-1};void*dev[2]={0},*h=NULL;unsigned char*hs[2]={0},*expected=NULL,*got=NULL;
 struct ibv_device**list=NULL;struct ibv_context*ctx=NULL;struct ibv_pd*pd=NULL;struct ibv_cq*cq[2]={0};struct ibv_qp*q[2]={0};struct ibv_mr*hm[2]={0},*dm[2]={0};union ibv_gid gid;struct ibv_port_attr port;
 int access=IBV_ACCESS_LOCAL_WRITE|IBV_ACCESS_REMOTE_WRITE|IBV_ACCESS_REMOTE_READ;
 /* All destinations are local QPs on the same explicitly selected NIC/GID; no other host. */
 list=ibv_get_device_list(&n);CK(list);
 for(int i=0;i<n;i++)if(!strcmp(ibv_get_device_name(list[i]),argv[1])){ctx=ibv_open_device(list[i]);break;}
 CK(ctx);CK(ibv_query_port(ctx,1,&port)==0);CK(port.state==IBV_PORT_ACTIVE);
 CK(ibv_query_gid(ctx,1,idx,&gid)==0);
 /* Require an IPv4-mapped local RoCE v2 GID, not a peer address. */
 CK(gid.raw[10]==0xff&&gid.raw[11]==0xff);
 pd=ibv_alloc_pd(ctx);CK(pd);
 for(int i=0;i<2;i++){cq[i]=ibv_create_cq(ctx,32,NULL,NULL,0);CK(cq[i]);
  struct ibv_qp_init_attr a={0};a.send_cq=cq[i];a.recv_cq=cq[i];a.qp_type=IBV_QPT_RC;a.cap.max_send_wr=8;a.cap.max_recv_wr=8;a.cap.max_send_sge=1;a.cap.max_recv_sge=1;
  q[i]=ibv_create_qp(pd,&a);CK(q[i]);CK(init_qp(q[i])==0);
  CK(posix_memalign((void**)&hs[i],4096,LEN)==0);memset(hs[i],0,LEN);hm[i]=ibv_reg_mr(pd,hs[i],LEN,access);CK(hm[i]);
 }
 enum ibv_mtu mtu=port.active_mtu<IBV_MTU_1024?port.active_mtu:IBV_MTU_1024;
 CK(to_rtr(q[0],q[1],gid,idx,0x51ae2,mtu)==0);CK(to_rtr(q[1],q[0],gid,idx,0x51ae1,mtu)==0);
 CK(to_rts(q[0],0x51ae1)==0);CK(to_rts(q[1],0x51ae2)==0);
 pattern(hs[0],LEN,7);CK(send_write(q[0],cq[0],hs[0],hm[0],hs[1],hm[1],LEN,1)==0);CK(memcmp(hs[0],hs[1],LEN)==0);puts("HOST_LOOPBACK_CONTROL_PASS");
 h=dlopen(argv[5],RTLD_NOW|RTLD_LOCAL);CK(h);
 #define SYM(v,s) do {*(void**)(&v)=dlsym(h,s);CK(v);}while(0)
 SYM(hcount,"hipGetDeviceCount");SYM(hset,"hipSetDevice");SYM(hpci,"hipDeviceGetPCIBusId");SYM(hmalloc,"hipMalloc");SYM(hfree,"hipFree");SYM(hcopy,"hipMemcpy");SYM(hsync,"hipDeviceSynchronize");SYM(hfd,"hipMemGetHandleForAddressRange");
 HC(hcount(&cnt));CK(cnt==2);
 for(int i=0;i<2;i++){char pci[64]={0};HC(hpci(pci,sizeof(pci),i));CK(!strcmp(pci,argv[3+i]));HC(hset(i));HC(hmalloc(&dev[i],LEN));HC(hfd(&fd[i],dev[i],LEN,1,0));CK(fd[i]>=0);
  dm[i]=ibv_reg_dmabuf_mr(pd,0,LEN,(uint64_t)(uintptr_t)dev[i],fd[i],access);CK(dm[i]);printf("HBM_DMABUF_MR_PASS card=%d bytes=%d\n",i,LEN);
 }
 expected=malloc(LEN);got=malloc(LEN);CK(expected&&got);
 uint64_t wrid=2;
 for(int i=0;i<2;i++)for(int j=0;j<2;j++){int dest=1-i;size_t size=j?LEN:65536; pattern(expected,LEN,11+i*7+j);memset(got,0,LEN);
  HC(hset(i));HC(hcopy(dev[i],expected,LEN,1));HC(hsync());HC(hset(dest));HC(hcopy(dev[dest],got,LEN,1));HC(hsync());
  CK(send_write(q[i],cq[i],dev[i],dm[i],dev[dest],dm[dest],size,wrid++)==0);
  HC(hset(dest));HC(hsync());HC(hcopy(got,dev[dest],LEN,2));CK(memcmp(got,expected,size)==0);
  for(size_t k=size;k<LEN;k++){CK(got[k]==0);}
  printf("HBM_LOOPBACK_WRITE_PASS src_card=%d dst_card=%d bytes=%zu guard=unchanged\n",i,dest,size);
 }
 puts("HBM_DMA_BUF_LOCAL_BIDIRECTIONAL_RDMA_PASS");rc=0;
done:
 /* Destroy owned QPs before MR deregistration and free. */
 for(int i=0;i<2;i++)if(q[i]&&ibv_destroy_qp(q[i]))rc=1;
 for(int i=0;i<2;i++){if(dm[i]&&ibv_dereg_mr(dm[i]))rc=1;if(hm[i]&&ibv_dereg_mr(hm[i]))rc=1;
  if(fd[i]>=0)close(fd[i]);
  if(dev[i]&&hset&&hfree){if(hset(i)||hfree(dev[i]))rc=1;}
  free(hs[i]);if(cq[i]&&ibv_destroy_cq(cq[i]))rc=1;
 }
 free(expected);free(got);
 if(pd&&ibv_dealloc_pd(pd))rc=1;
 if(ctx&&ibv_close_device(ctx))rc=1;
 if(list)ibv_free_device_list(list);
 if(h)dlclose(h);
 printf("PROBE_EXIT=%d\n",rc);return rc;
}

