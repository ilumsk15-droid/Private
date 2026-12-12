"""Threads 公式API (graph.threads.net) の最小クライアント。

投稿は2段階: コンテナ作成 → 公開。
https://developers.facebook.com/docs/threads/posts
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request

API_BASE = "https://graph.threads.net/v1.0"


class ThreadsAPIError(RuntimeError):
    pass


class ThreadsClient:
    def __init__(self, access_token: str, user_id: str = "me", *,
                 api_base: str = API_BASE, sleep=time.sleep, opener=None):
        if not access_token:
            raise ThreadsAPIError("THREADS_ACCESS_TOKEN が設定されていません")
        self._token = access_token
        self._user_id = user_id
        self._base = api_base.rstrip("/")
        self._sleep = sleep
        self._open = opener or urllib.request.urlopen

    # --- low level -------------------------------------------------------
    def _request(self, method: str, path: str, params: dict) -> dict:
        params = {k: v for k, v in params.items() if v is not None}
        params["access_token"] = self._token
        data = urllib.parse.urlencode(params)
        url = f"{self._base}/{path.lstrip('/')}"
        if method == "GET":
            req = urllib.request.Request(f"{url}?{data}", method="GET")
        else:
            req = urllib.request.Request(url, data=data.encode(), method=method)
        try:
            with self._open(req, timeout=30) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as e:
            body = e.read().decode(errors="replace")
            try:
                msg = json.loads(body).get("error", {}).get("message", body)
            except ValueError:
                msg = body
            # トークンはURLに含まれるため、URLはログに出さない
            raise ThreadsAPIError(f"{method} {path} 失敗 (HTTP {e.code}): {msg}") from None

    # --- publishing ------------------------------------------------------
    def create_container(self, text: str, image_url: str | None = None,
                         topic_tag: str | None = None) -> str:
        params = {"text": text, "topic_tag": topic_tag or None}
        if image_url:
            params.update(media_type="IMAGE", image_url=image_url)
        else:
            params["media_type"] = "TEXT"
        res = self._request("POST", f"{self._user_id}/threads", params)
        if "id" not in res:
            raise ThreadsAPIError(f"コンテナIDが返りませんでした: {res}")
        return res["id"]

    def wait_until_ready(self, container_id: str, *, timeout: int = 120,
                         interval: int = 5) -> None:
        waited = 0
        while True:
            res = self._request("GET", container_id,
                                {"fields": "status,error_message"})
            status = res.get("status")
            if status in ("FINISHED", "PUBLISHED"):
                return
            if status in ("ERROR", "EXPIRED"):
                raise ThreadsAPIError(
                    f"コンテナ {container_id} が {status}: {res.get('error_message')}")
            if waited >= timeout:
                raise ThreadsAPIError(
                    f"コンテナ {container_id} が {timeout} 秒以内に準備できませんでした")
            self._sleep(interval)
            waited += interval

    def publish(self, container_id: str) -> str:
        res = self._request("POST", f"{self._user_id}/threads_publish",
                            {"creation_id": container_id})
        if "id" not in res:
            raise ThreadsAPIError(f"投稿IDが返りませんでした: {res}")
        return res["id"]

    def post(self, text: str, image_url: str | None = None,
             topic_tag: str | None = None) -> str:
        try:
            container_id = self.create_container(text, image_url, topic_tag)
        except ThreadsAPIError as e:
            if not topic_tag:
                raise
            # トピック指定が原因で失敗しても、投稿自体は止めない
            print(f"[注意] トピック「{topic_tag}」付きで失敗したので、トピックなしで再試行: {e}")
            container_id = self.create_container(text, image_url)
        self.wait_until_ready(container_id)
        return self.publish(container_id)

    # --- misc ------------------------------------------------------------
    def publishing_limit(self) -> dict:
        res = self._request("GET", f"{self._user_id}/threads_publishing_limit",
                            {"fields": "quota_usage,config"})
        data = res.get("data") or [{}]
        return data[0]

    def refresh_token(self) -> dict:
        """長期トークン(60日)を延長する。新しいトークンと有効秒数を返す。"""
        base = self._base.rsplit("/", 1)[0]  # バージョンなしのパス
        client = ThreadsClient(self._token, api_base=base, opener=self._open)
        return client._request("GET", "refresh_access_token",
                               {"grant_type": "th_refresh_token"})
