"""Halaman Admin: kelola akun (username & password)."""
import streamlit as st

import services

me = st.session_state.get("user")

if not services.is_admin(me):  # pengaman tambahan; menu Admin juga disembunyikan di app.py
    st.error("Halaman ini hanya untuk admin.")
    st.stop()

with st.container(key="admin_box"):  # lebar dibatasi lewat style.css (.st-key-admin_box)
    st.subheader("Admin")
    msg = st.session_state.pop("admin_msg", None)
    if msg:
        st.success(msg)


    def run(action, success):
        """Jalankan aksi backend. Gagal -> tampilkan pesan; berhasil -> simpan pesan lalu muat ulang."""
        try:
            action()
        except ValueError as e:
            st.error(str(e))
        except OSError as e:
            st.error(f"Gagal menyimpan file akun: {e}")
        else:
            st.session_state["admin_msg"] = success
            st.rerun()


    # ---------- Akun saya (semua user) ----------
    with st.container(border=True):
        st.markdown(f"**Akun saya** · {me}")
        with st.form("form_my_password", clear_on_submit=True):
            old = st.text_input("Password lama", type="password")
            new = st.text_input("Password baru", type="password")
            again = st.text_input("Ulangi password baru", type="password")
            submitted = st.form_submit_button("Simpan password")
        if submitted:
            if new != again:
                st.error("Password baru dan pengulangannya tidak sama.")
            else:
                run(lambda: services.change_own_password(me, old, new), "Password berhasil diubah.")

    # ---------- Kelola user (admin) ----------
    users = services.list_users()
    if services.is_demo():
        st.warning("Belum ada bagian [users] di secrets.toml (sedang memakai akun demo). "
                   "Menyimpan perubahan akan membuat bagian tersebut.")

    with st.container(border=True):
        st.markdown("**Daftar user**")
        st.caption(f"File akun: {services.users_file()}")
        st.dataframe([{"Username": u, "Role": "Admin" if services.is_admin(u) else "User"}
                      for u in users], hide_index=True, width="stretch")

        t_add, t_pw, t_name, t_del = st.tabs(
            ["Tambah user", "Ganti password", "Ganti username", "Hapus user"])

        with t_add:
            with st.form("form_add", clear_on_submit=True):
                u = st.text_input("Username")
                p = st.text_input("Password", type="password")
                p2 = st.text_input("Ulangi password", type="password")
                submitted = st.form_submit_button("Tambah user")
            if submitted:
                if p != p2:
                    st.error("Password dan pengulangannya tidak sama.")
                else:
                    run(lambda: services.add_user(u, p), f"User {u.strip()} ditambahkan.")

        with t_pw:
            with st.form("form_pw", clear_on_submit=True):
                u = st.selectbox("User", users)
                p = st.text_input("Password baru", type="password")
                p2 = st.text_input("Ulangi password baru", type="password")
                submitted = st.form_submit_button("Simpan password")
            if submitted:
                if p != p2:
                    st.error("Password baru dan pengulangannya tidak sama.")
                else:
                    run(lambda: services.set_password(u, p), f"Password {u} berhasil diubah.")

        with t_name:
            renamable = [x for x in users if not services.is_admin(x)]
            if not renamable:
                st.info("Tidak ada user yang bisa diganti username-nya (akun admin tidak bisa diganti).")
            else:
                with st.form("form_rename", clear_on_submit=True):
                    u = st.selectbox("User", renamable)
                    new_name = st.text_input("Username baru")
                    submitted = st.form_submit_button("Simpan username")
                if submitted:
                    run(lambda: services.rename_user(u, new_name),
                        f"Username {u} diganti menjadi {new_name.strip()}.")

        with t_del:
            deletable = [x for x in users if not services.is_admin(x) and x != me]
            if not deletable:
                st.info("Tidak ada user yang bisa dihapus (akun admin dan akun Anda sendiri dilindungi).")
            else:
                with st.form("form_delete", clear_on_submit=True):
                    u = st.selectbox("User", deletable)
                    sure = st.checkbox("Saya yakin ingin menghapus user ini")
                    submitted = st.form_submit_button("Hapus user")
                if submitted:
                    if not sure:
                        st.error("Centang konfirmasi terlebih dahulu.")
                    else:
                        run(lambda: services.delete_user(u, me), f"User {u} dihapus.")