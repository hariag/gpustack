from vllm.distributed.kv_transfer.kv_connector.factory import KVConnectorFactory
KVConnectorFactory.register_connector('LeaseProbeConnector','dot_lease_probe','LeaseProbeConnector')
if __name__=='__main__':
    from vllm.entrypoints.cli.main import main
    main()
