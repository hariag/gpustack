# Adding a GPU Cluster Using Kubernetes

TokenFlash supports adding a Kubernetes cluster as a GPU cluster.

## Preparation

Configure the container runtime for each target node and register the corresponding RuntimeClass in Kubernetes. These steps use K3s.

## Create Kubernetes Cluster

Please refer to the steps in [Register Kubernetes Cluster](../user-guide/cluster-management.md#register-kubernetes-cluster)

Open **Advanced options** and check the following values before saving.

| Setting | What to check |
| --- | --- |
| Namespace | Leave this empty to use `tokenflash-system`. |
| Data volume | Keep the first volume named `tokenflash-data-dir`. Its read-write mount inside the container is fixed at `/var/lib/tokenflash`. |
| Host path | The default is `/var/lib/tokenflash` on each worker. If your data already exists elsewhere, use its actual path. Creating an empty directory does not migrate existing files. |
| Image registry | Add pull credentials for private images. If you specify a default registry, make sure each node can reach it. |
| Node selector | Match labels on the nodes that should run workers. A selector that matches no nodes prevents scheduling. |

Click **Save** to create the cluster.

After creating the `Kubernetes` cluster, select one or more hardware types under **Select Hardware Type**. For CPU-only clusters, select `CPU Node`.

![nvidia-gpu-vendor](../assets/tutorials/adding-gpucluster-using-kubernetes/nvidia-gpu-vendor.png)

Click **Next** to get the environment check script, which verifies that the cluster is ready to register. Run the script on the host where k3s is installed.

![check-environment](../assets/tutorials/adding-gpucluster-using-kubernetes/check-environment.png)

Please keep in mind that, the `runtimeclass` resource in k8s is just a data record and doesn't represent the container runtime is well configured in every node. Make sure the container runtime for specified GPU vendor is configured or the worker won't be able to start.

Copy the script in **Run Command** step and run it in the k3s installed host.

![run-command](../assets/tutorials/adding-gpucluster-using-kubernetes/run-command.png)

## Waiting for Workers to be Provisioned

After applying the manifests to your cluster, wait for the nodes to appear on the **Workers** page.

Once the worker reaches the `Ready` status, you can deploy models on it.
