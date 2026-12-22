from vllm.distributed.kv_transfer.kv_connector.factory import KVConnectorFactory

KVConnectorFactory.register_connector(
    "LeaseReceiptConnector", "dot_receipt_connector", "LeaseReceiptConnector"
)

if __name__ == "__main__":
    from vllm.entrypoints.cli.main import main

    main()
