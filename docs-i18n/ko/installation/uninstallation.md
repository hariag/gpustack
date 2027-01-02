# 설치 제거 { #uninstallation }

Docker로 설치한 환경을 제거하기 전에 컨테이너와 연결된 볼륨을 확인한 후 대상 컨테이너를 정상 종료합니다. 다음 명령은 데이터 볼륨을 유지합니다.

```bash
docker inspect tokenflash --format "{{json .Mounts}}"
docker stop -t 60 tokenflash && docker rm tokenflash
```

데이터를 별도로 삭제하기 전에 볼륨의 용도를 확인합니다. 재설치하거나 롤백하려면 볼륨을 보존하세요. 특히 Compose를 사용했다면 `tokenflash-data`를 실제 볼륨 이름으로 바꾸세요.

```bash
docker volume inspect tokenflash-data
```
